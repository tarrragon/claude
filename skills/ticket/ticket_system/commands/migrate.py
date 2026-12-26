"""
Ticket 遷移命令模組

把 Ticket（含其待辦子孫）搬到另一個版本：票 ID 不變，只改 frontmatter 的 version
欄位並搬檔到目標版本目錄。支援單一遷移與批量遷移。
"""
# 防止直接執行此模組
if __name__ == "__main__":
    from ticket_system.lib.messages import print_not_executable_and_exit
    print_not_executable_and_exit()



import argparse
import json
import re
import shutil
import sys
import yaml
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List, Set

from ticket_system.lib.ui_constants import SEPARATOR_PRIMARY
from ticket_system.lib.ticket_loader import (
    get_tickets_dir,
    save_ticket,
    resolve_version,
)
from ticket_system.constants import BACKLOG_VERSION
from ticket_system.lib.audit_version import check_blocked_ticket
from ticket_system.lib.constants import STATUS_PENDING
from ticket_system.lib.paths import get_ticket_state_root, iter_ticket_dirs
from ticket_system.lib.file_lock import file_lock
from ticket_system.lib.parser import parse_frontmatter
from ticket_system.lib.ticket_validator import validate_ticket_id
from ticket_system.lib.id_parser import extract_core_ticket_id
from ticket_system.lib.messages import (
    ErrorMessages,
    MigrationMessages,
    WarningMessages,
    InfoMessages,
    format_error,
    format_warning,
    format_info,
)
from ticket_system.lib.command_tracking_messages import (
    MigrateMessages,
)
from ticket_system.lib.git_utils import (
    EXIT_AUTO_COMMIT_FAILED,
    commit_ticket_mds_reporting,
    paths_in_head,
)

# scope_blocker 有值代表該票是凍結範圍內的必要票，搬出版本須明示旗標
SCOPE_BLOCKER_REFUSED = (
    "拒絕搬移 {ticket_id}：帶 scope_blocker（{reason}）。"
    "確認要搬出凍結範圍時加 --allow-scope-blocker"
)
_TARGET_EXISTS = "目標 {path} 已存在，拒絕覆寫；來源票保留"
_SOURCE_GONE = "{ticket_id} 的來源 {path} 在鎖內已不存在（疑似並行遷移已搬走），中止"
ARG_ALLOW_SCOPE_BLOCKER = "明示放行帶 scope_blocker 的票搬移（預設拒絕）"

_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_TERMINAL_STATUSES = ("completed", "closed")
_SUBTREE_PREFLIGHT_FAILED = "[ERROR] 子樹遷移 preflight 失敗（零寫入），共 {count} 項："
_SUBTREE_MIDWAY_FAILED = "[ERROR] 子樹遷移中途失敗：{error}；以下檔案已寫入工作區："
_ALREADY_THERE = "[INFO] {ticket_id} 已在版本 {version}，無需搬移"
_UNBLOCKED = "[解鎖] {ticket_id}：前驅皆已結案，blocked → pending"
_DRY_RUN_UNBLOCK = "  {ticket_id}: blocked → pending"
_BLOCKER_NOT_FOUND = "[WARNING] {ticket_id}：查不到前驅票 {blockers}，維持 blocked"


@dataclass
class _MigrationRecord:
    """一次成功遷移寫入工作區的檔案集合，供呼叫端併成單一提交。"""

    ticket_id: str
    target_path: Path
    source_path: Path
    # 有子孫的票連帶遷移時，根票 record 帶其餘成員的 record（與根票併成同一提交）
    subtree: List["_MigrationRecord"] = field(default_factory=list)


def _load_ticket_from_path(ticket_path: Path) -> Optional[Dict[str, Any]]:
    """從檔案路徑載入 Ticket（含 body 於 `_body`）；載入失敗回 None。"""
    if not ticket_path.exists():
        return None

    try:
        with open(ticket_path, "r", encoding="utf-8") as f:
            content = f.read()
        # 保留 body 至 ticket["_body"]，否則 save_ticket 寫回時 body 預設空字串，
        # 會截斷整個 Execution Log（資料損壞）
        ticket, body = parse_frontmatter(content)
        if ticket:
            ticket["_body"] = body
        return ticket if ticket else None
    except Exception:
        # 無法載入的檔案（YAML 解析錯誤等）跳過，不影響整個遷移流程
        return None


def _backup_path(path: Path) -> Optional[Path]:
    """備份票檔到 .claude/migration-backups/<時間戳>/，失敗回 None。"""
    root = get_ticket_state_root()
    backup_dir = root / ".claude" / "migration-backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        return None
    backup_path = backup_dir / path.name
    try:
        shutil.copy2(path, backup_path)
        return backup_path
    except (IOError, OSError) as e:
        print(format_warning(WarningMessages.BACKUP_FAILED, error=str(e)))
        return None


def _iter_all_ticket_files() -> List[Path]:
    """所有票目錄（扁平、三層版本目錄與 backlog）下的票檔，路徑排序。"""
    return [f for d in iter_ticket_dirs(get_ticket_state_root()) for f in sorted(d.glob("*.md"))]


def _locate_ticket(ticket_id: str) -> Optional[Path]:
    """依檔名（票 ID）在所有版本目錄找票檔；票已搬離出生版本目錄也找得到。"""
    for path in _iter_all_ticket_files():
        if path.stem == ticket_id:
            return path
    return None


def _collect_subtree(source_id: str) -> List[tuple]:
    """收集 source 的待搬子孫：ID 前綴 `source.` 且 status 非終態者，回傳 [(id, path, ticket)]（依 ID 排序）。

    completed／closed 的子孫留在原版本（歷史紀錄穩定），不屬成員；其祖先鏈上
    有被留下者的子孫也一併留下（搬走會失去父票）。
    """
    prefix = source_id + "."
    found = {}
    for path in _iter_all_ticket_files():
        ticket = _load_ticket_from_path(path)
        tid = (ticket or {}).get("id") or extract_core_ticket_id(path.stem)
        if ticket and tid.startswith(prefix):
            found[tid] = (path, ticket)
    kept: List[str] = []
    moved = []
    for tid in sorted(found):  # 祖先 ID 必排在後代之前
        path, ticket = found[tid]
        under_kept = any(tid.startswith(k + ".") for k in kept)
        if under_kept or ticket.get("status") in _TERMINAL_STATUSES:
            kept.append(tid)
        else:
            moved.append((tid, path, ticket))
    return moved


def _validate_target_version(target_version: str) -> Optional[str]:
    """目標版本須為 X.Y.Z 且已在 todolist.yaml 註冊；通過回 None，否則回錯誤訊息。

    傳入完整票號（舊介面）時回新用法提示，不猜測意圖。
    """
    from ticket_system.lib.version import is_version_registered

    if validate_ticket_id(target_version):
        return MigrateMessages.ERR_TARGET_IS_TICKET_ID.format(target=target_version)
    if not _VERSION_RE.match(target_version) and target_version != BACKLOG_VERSION:
        return MigrateMessages.ERR_TARGET_VERSION_INVALID.format(target=target_version)
    if is_version_registered(target_version):
        return None
    return ErrorMessages.VERSION_NOT_REGISTERED.format(version=target_version)


def _preflight(members: List[tuple], target_version: str) -> List[str]:
    """子樹遷移的前置檢查（目標檔不得已存在於別處），回傳失敗項訊息（空表示通過）。"""
    failures: List[str] = []
    target_dir = get_tickets_dir(target_version)
    for tid, path, _ticket in members:
        dest = target_dir / f"{tid}.md"
        if dest != path and dest.exists():
            failures.append(_TARGET_EXISTS.format(path=dest))
    return failures


def _recheck_blocked(tid: str, ticket: Dict[str, Any], unblocked_message: str) -> bool:
    """blocked 票重算解鎖並印出結果；回傳是否應改為 pending（不修改 ticket）。"""
    check = check_blocked_ticket(ticket)
    if check is None:
        return False
    resolved, missing = check
    if resolved:
        print(unblocked_message.format(ticket_id=tid))
    elif missing:
        print(_BLOCKER_NOT_FOUND.format(ticket_id=tid, blockers=", ".join(missing)))
    return resolved


def _migrate_ticket_files(
    version: str,
    source_id: str,
    target_version: str,
    dry_run: bool = False,
    backup: bool = True,
    force_overwrite: bool = False,
    reserved: Optional[Set[str]] = None,
    allow_scope_blocker: bool = False,
) -> tuple:
    """搬移單票與其待辦子孫的檔案（寫入工作區，不提交）。

    票 ID、parent_id、children、chain、previous_ids 一律不動，只改 version 欄位並搬檔。
    不取配號鎖：不發新 ID，目標檔衝突由 preflight 擋下（同 ID 檔已存在即拒絕）。
    version、force_overwrite、reserved 為相容舊呼叫端而保留，無作用。

    Returns:
        (exit code, _MigrationRecord | None)：0 成功, 1 失敗, 2 來源 Ticket 不存在；
        僅實際寫入成功時帶 record。
    """
    if not validate_ticket_id(source_id):
        print(MigrateMessages.INVALID_TICKET_ID_FORMAT)
        return 1, None

    version_error = _validate_target_version(target_version)
    if version_error:
        print(format_error(version_error))
        return 1, None

    source_path = _locate_ticket(source_id)
    ticket = _load_ticket_from_path(source_path) if source_path else None
    if not ticket:
        return 2, None

    scope_blocker = ticket.get("scope_blocker")
    if scope_blocker and not allow_scope_blocker:
        print(format_error(SCOPE_BLOCKER_REFUSED.format(
            ticket_id=source_id, reason=scope_blocker)))
        return 1, None

    members = [(source_id, source_path, ticket), *_collect_subtree(source_id)]
    if all(str(t.get("version")) == target_version for _i, _p, t in members):
        print(format_info(_ALREADY_THERE, ticket_id=source_id, version=target_version))
        return 0, None

    failures = _preflight(members, target_version)
    if failures:
        print(format_error(_SUBTREE_PREFLIGHT_FAILED, count=len(failures)))
        for failure in failures:
            print(f"  - {failure}")
        return 1, None

    if dry_run:
        print(format_info(MigrateMessages.DRY_RUN_HEADER, source_id=source_id,
                          target_version=target_version))
        print(f"{MigrateMessages.DRY_RUN_TITLE_PREFIX} {ticket.get('title', 'N/A')}")
        print(f"{MigrateMessages.DRY_RUN_STATUS_PREFIX} {ticket.get('status', 'N/A')}")
        for tid, _p, member in members:
            print(f"  {tid}: version {member.get('version')} → {target_version}")
        for tid, _p, member in members:
            _recheck_blocked(tid, member, _DRY_RUN_UNBLOCK)
        return 0, None

    if backup:
        for _tid, path, _t in members:
            backup_path = _backup_path(path)
            if backup_path:
                print(format_info(InfoMessages.FILE_BACKED_UP, path=str(backup_path)))
            else:
                print(format_warning(WarningMessages.BACKUP_SKIPPED))

    target_dir = get_tickets_dir(target_version)
    target_dir.mkdir(parents=True, exist_ok=True)
    records: List[_MigrationRecord] = []
    written: List[Path] = []
    try:
        # 依 ID 排序逐一取鎖；每個成員只持有自己的來源檔鎖，不同時持有多把，無死鎖
        for tid, old_path, snapshot in sorted(members, key=lambda m: m[0]):
            dest = target_dir / f"{tid}.md"
            with file_lock(old_path):
                # 鎖內重新載入：載入快照後他方（create --parent、track）的更新不可被覆蓋
                member = _load_ticket_from_path(old_path)
                if member is None:
                    raise OSError(_SOURCE_GONE.format(ticket_id=tid, path=old_path))
                if dest != old_path and dest.exists():
                    raise OSError(_TARGET_EXISTS.format(path=dest))
                member["version"] = target_version
                if _recheck_blocked(tid, member, _UNBLOCKED):
                    member["status"] = STATUS_PENDING
                save_ticket(member, dest)
                written.append(dest)
                if old_path != dest and old_path.exists():
                    old_path.unlink()
            records.append(_MigrationRecord(ticket_id=tid, target_path=dest, source_path=old_path))
    except (IOError, OSError) as e:
        print(format_error(_SUBTREE_MIDWAY_FAILED, error=str(e)))
        for path in written:
            print(f"  {path}")
        return 1, None

    records[0].subtree = records[1:]
    suffix = f"（含子孫共 {len(records)} 張）" if len(records) > 1 else ""
    print(format_info(MigrateMessages.INFO_MIGRATED, source_id=source_id,
                      target_version=target_version) + suffix)
    return 0, records[0]


def _flatten_records(records: List[_MigrationRecord]) -> List[_MigrationRecord]:
    """展開根票 record 帶的子樹成員，供併成單一提交。"""
    return [item for record in records for item in (record, *record.subtree)]


def _commit_migrations(records: List[_MigrationRecord]) -> bool:
    """把成功遷移的全部檔案以單一隔離提交入庫（新檔與刪除的舊檔）。

    Returns:
        True 表提交最終失敗（呼叫端應回 EXIT_AUTO_COMMIT_FAILED）。
    """
    records = _flatten_records(records)
    if not records:
        return False
    paths = [str(r.target_path) for r in records if r.target_path.exists()]
    removed = [str(r.source_path) for r in records if r.source_path != r.target_path]
    # 未入庫的來源檔搬走後工作區與 HEAD 皆無，交給 git 會 pathspec 不符；查詢失敗不過濾
    tracked = paths_in_head(removed, str(records[0].target_path.parent)) if removed else []
    paths.extend(removed if tracked is None else tracked)
    first = records[0]
    single = len(records) == 1
    return commit_ticket_mds_reporting(
        "migrate",
        paths,
        ticket_id=first.ticket_id,
        section="version" if single else f"{len(records)} tickets",
        operation="migrate",
    )


def _migrate_single_ticket(
    version: str,
    source_id: str,
    target_version: str,
    dry_run: bool = False,
    backup: bool = True,
    force_overwrite: bool = False,
    reserved: Optional[Set[str]] = None,
    allow_scope_blocker: bool = False,
) -> int:
    """遷移單一 Ticket（含待辦子孫）並以單一 commit 入庫。

    Returns:
        int: exit code (0 成功, 1 失敗, 2 來源 Ticket 不存在,
        EXIT_AUTO_COMMIT_FAILED 檔案已寫入但提交最終失敗)
    """
    rc, record = _migrate_ticket_files(
        version, source_id, target_version, dry_run, backup, force_overwrite, reserved,
        allow_scope_blocker,
    )
    if rc == 0 and record and _commit_migrations([record]):
        return EXIT_AUTO_COMMIT_FAILED
    return rc


def _load_migration_config(config_file: str) -> Optional[List[Dict[str, str]]]:
    """載入遷移配置檔案（.yaml／.json），回傳遷移清單；載入失敗回 None。"""
    config_path = Path(config_file)

    if not config_path.exists():
        print(f"{MigrateMessages.CONFIG_FILE_NOT_FOUND} {config_file}")
        return None

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            if config_file.endswith(".yaml") or config_file.endswith(".yml"):
                data = yaml.safe_load(f)
            elif config_file.endswith(".json"):
                data = json.load(f)
            else:
                print(MigrateMessages.CONFIG_FORMAT_NOT_SUPPORTED)
                return None

        if not isinstance(data, dict) or "migrations" not in data:
            print(MigrateMessages.CONFIG_FORMAT_INVALID)
            return None

        migrations = data["migrations"]
        if not isinstance(migrations, list):
            print(MigrateMessages.MIGRATIONS_FIELD_NOT_LIST)
            return None

        return migrations

    except (IOError, OSError, yaml.YAMLError, json.JSONDecodeError) as e:
        print(f"{MigrateMessages.CONFIG_LOAD_FAILED} {e}")
        return None


def _batch_migrate(
    version: str,
    config_file: str,
    dry_run: bool = False,
    backup: bool = True,
    force_overwrite: bool = False,
    reserved: Optional[Set[str]] = None,
    allow_scope_blocker: bool = False,
) -> int:
    """批量遷移 Tickets；每筆為 `{source, target_version}`（來源鍵 `from` 亦接受）。

    舊格式（`to`／`target` 為票號、無 target_version）該筆報錯並計為失敗。

    Returns:
        int: exit code (0 全部成功, 1 部分失敗, 2 全部失敗)
    """
    migrations = _load_migration_config(config_file)
    if not migrations:
        return 1

    print(format_info(MigrationMessages.LOAD_MIGRATIONS, count=len(migrations)))

    success_count = 0
    fail_count = 0
    skip_count = 0
    records: List[_MigrationRecord] = []

    for migration in migrations:
        if not isinstance(migration, dict):
            print(format_warning(WarningMessages.INVALID_MIGRATION_ITEM))
            skip_count += 1
            continue

        source_id = migration.get("source") or migration.get("from")
        target_version = migration.get("target_version")

        if not target_version and (migration.get("to") or migration.get("target")):
            print(format_error(MigrateMessages.ERR_CONFIG_LEGACY_TARGET,
                               source_id=source_id or "?"))
            fail_count += 1
            continue
        if not source_id or not target_version:
            print(format_warning(WarningMessages.MIGRATION_ITEM_INCOMPLETE))
            skip_count += 1
            continue

        print()
        result, record = _migrate_ticket_files(
            version, source_id, str(target_version), dry_run, backup, force_overwrite, reserved,
            allow_scope_blocker,
        )

        if result == 0:
            success_count += 1
            if record:
                records.append(record)
        elif result == 2:
            skip_count += 1
        else:
            fail_count += 1

    print()
    print(SEPARATOR_PRIMARY)
    print(format_info(MigrateMessages.MIGRATION_SUMMARY))
    print(format_info(MigrationMessages.SUCCESS_COUNT, count=success_count))
    print(format_info(MigrationMessages.FAIL_COUNT, count=fail_count))
    print(format_info(MigrationMessages.SKIP_COUNT, count=skip_count))
    print(SEPARATOR_PRIMARY)

    # 整批只把成功項以單一 commit 提交；提交失敗的 75 優先於其餘結果
    if _commit_migrations(records):
        return EXIT_AUTO_COMMIT_FAILED
    if fail_count > 0:
        return 1 if success_count > 0 else 2
    return 0


def _warn_noop_flags(args: argparse.Namespace) -> None:
    """--reserve-id／--force-overwrite 已無作用，使用時於 stderr 提示（不中斷，不破壞既有腳本）。"""
    for flag, attr in (("--reserve-id", "reserve_id"), ("--force-overwrite", "force_overwrite")):
        if getattr(args, attr, None):
            sys.stderr.write(MigrateMessages.WARN_FLAG_NO_EFFECT.format(flag=flag) + "\n")


def execute(args: argparse.Namespace) -> int:
    """執行 migrate 命令"""
    version = resolve_version(getattr(args, "version", None))
    if not version:
        print(format_error(ErrorMessages.VERSION_NOT_DETECTED))
        return 1

    _warn_noop_flags(args)
    dry_run = getattr(args, "dry_run", False)
    backup = not getattr(args, "no_backup", False)
    allow_scope_blocker = getattr(args, "allow_scope_blocker", False)

    if getattr(args, "config", None):
        return _batch_migrate(
            version, args.config, dry_run, backup, allow_scope_blocker=allow_scope_blocker)

    source_id = getattr(args, "source_id", None)
    target_version = getattr(args, "target_version", None)
    if not source_id or not target_version:
        print(format_error(MigrateMessages.MISSING_PARAMETERS))
        return 1

    return _migrate_single_ticket(
        version, source_id, target_version, dry_run, backup,
        allow_scope_blocker=allow_scope_blocker,
    )


def register(subparsers: argparse._SubParsersAction) -> None:
    """註冊 migrate 子命令"""
    parser = subparsers.add_parser(
        "migrate",
        help=MigrateMessages.HELP_MIGRATE
    )

    parser.add_argument("source_id", nargs="?", help=MigrateMessages.ARG_SOURCE_ID)
    parser.add_argument("target_version", nargs="?", help=MigrateMessages.ARG_TARGET_VERSION)

    parser.add_argument("--config", metavar="FILE", help=MigrateMessages.ARG_CONFIG)
    parser.add_argument("--version", help=MigrateMessages.ARG_VERSION)
    parser.add_argument("--dry-run", action="store_true", help=MigrateMessages.ARG_DRY_RUN)
    parser.add_argument("--backup", action="store_true", default=True,
                        help=MigrateMessages.ARG_BACKUP)
    parser.add_argument("--no-backup", action="store_true", help=MigrateMessages.ARG_NO_BACKUP)
    parser.add_argument("--force-overwrite", action="store_true", default=False,
                        help=MigrateMessages.ARG_FORCE_OVERWRITE)
    parser.add_argument("--allow-scope-blocker", action="store_true", default=False,
                        help=ARG_ALLOW_SCOPE_BLOCKER)
    parser.add_argument("--reserve-id", action="append", metavar="ID",
                        help=MigrateMessages.ARG_RESERVE_ID)

    parser.set_defaults(func=execute)
