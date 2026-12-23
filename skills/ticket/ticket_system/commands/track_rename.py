"""
ticket track rename 子命令

只換序號的改號：搬票檔改名、改寫各票的關聯欄位引用、舊號記入 previous_ids，
並列出內文、discovered_during、chain 仍含舊號字面的位置（只報告不改寫）。

格式：
  ticket track rename <舊號> <新號> [--dry-run] [--version <v>]

設計要點：
- 先完成全部檢查與全部新內容的計算，再寫第一個檔；任何檢查未過回 1 且零寫入
- 寫入中途失敗時以記憶體內的原內容回復，已寫的新檔移除、已刪的舊檔還原
- 重依賴在 execute_rename 內才匯入：匯入失敗只讓本命令回 1，不拖垮 track 其他子命令
"""

if __name__ == "__main__":
    import sys
    print("[ERROR] 此檔案不支援直接執行，請使用 ticket track rename")
    sys.exit(1)


import argparse
import re
import subprocess
import sys
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

LIST_REF_FIELDS = ("children", "blockedBy", "spawned_tickets", "relatedTo")
SCALAR_REF_FIELDS = ("parent_id", "source_ticket", "closed_by")
REPORT_ONLY_FRONTMATTER_FIELDS = ("discovered_during", "chain")
WARN_JSON_GLOBS = (".claude/dispatch-active.json", ".claude/handoff/pending/*.json")
EXIT_FAILED = 1


class RenameRefused(Exception):
    """檢查未過：帶全部拒絕原因，呼叫端印出後回 1，未寫任何檔。"""

    def __init__(self, reasons: List[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


@dataclass
class TicketFile:
    path: Path
    text: str
    fm: Dict[str, Any]
    body: str

    @property
    def stem(self) -> str:
        return self.path.stem


@dataclass
class AuxFile:
    """票目錄內首行不是 --- 的附屬文件：沒有關聯欄位，不改寫，只報告舊號位置。"""

    path: Path
    text: str

    @property
    def stem(self) -> str:
        return self.path.stem


@dataclass
class FileOp:
    """一個檔案的改動：src 改寫為 new_text 寫入 dst（dst != src 即改名）。"""

    src: Path
    dst: Path
    orig: str
    new_text: str
    changes: List[str] = field(default_factory=list)


@dataclass
class Plan:
    old_id: str
    new_id: str
    ops: List[FileOp]
    family_size: int
    report: List[str]
    json_warnings: List[str]
    pattern: "re.Pattern"


def _load_deps() -> Optional[SimpleNamespace]:
    """匯入重依賴；失敗寫 stderr 回 None（零寫入）。"""
    try:
        import yaml
        from ticket_system.commands.migrate import _iter_all_ticket_files
        from ticket_system.constants import TICKET_ID_RE
        from ticket_system.lib.file_lock import file_lock
        from ticket_system.lib.git_utils import (
            EXIT_AUTO_COMMIT_FAILED,
            commit_ticket_mds_reporting,
        )
        from ticket_system.lib.parser import _atomic_write_text, parse_frontmatter
        from ticket_system.lib.paths import get_ticket_state_root
    except ImportError as exc:
        sys.stderr.write(f"[ERROR] rename 依賴模組匯入失敗，未改動任何檔案：{exc}\n")
        return None
    return SimpleNamespace(
        yaml=yaml, iter_files=_iter_all_ticket_files, id_re=TICKET_ID_RE,
        file_lock=file_lock, exit_commit_failed=EXIT_AUTO_COMMIT_FAILED,
        commit=commit_ticket_mds_reporting, write_text=_atomic_write_text,
        parse_frontmatter=parse_frontmatter, state_root=get_ticket_state_root,
    )


def _has_frontmatter_marker(text: str) -> bool:
    return text.split("\n", 1)[0].rstrip("\r") == "---"


def _load_tickets(deps: SimpleNamespace) -> "tuple[List[TicketFile], List[AuxFile]]":
    """讀入票目錄內全部 md。

    首行不是 --- 者為附屬文件（不擋）；首行是 --- 但解析失敗、為空或不是字典，
    以及讀檔失敗，一律拒絕（壞檔可能藏著引用）。
    """
    tickets: List[TicketFile] = []
    aux: List[AuxFile] = []
    broken: List[str] = []
    for path in deps.iter_files():
        try:
            text = path.read_text(encoding="utf-8")
            if not _has_frontmatter_marker(text):
                aux.append(AuxFile(path=path, text=text))
                continue
            fm, body = deps.parse_frontmatter(text)
        except Exception as exc:
            broken.append(f"{path.name} 無法讀取或解析（{type(exc).__name__}: {exc}）")
            continue
        if not isinstance(fm, dict) or not fm:
            broken.append(f"{path.name} 沒有可解析的 frontmatter")
            continue
        tickets.append(TicketFile(path=path, text=text, fm=fm, body=body))
    if broken:
        raise RenameRefused([f"票檔無法解析，拒絕改號（零寫入）：{b}" for b in broken])
    return tickets, aux


def _check_aux_names(aux: List[AuxFile], old_id: str, new_id: str) -> List[str]:
    """附屬文件的檔名不得正好是舊號、新號或其子孫號（會與改號衝突）。"""
    def clashes(stem: str) -> bool:
        return any(stem == base or stem.startswith(base + ".") for base in (old_id, new_id))

    return [f"附屬文件 {a.path.name} 的檔名與舊號或新號（含子孫號）相同，拒絕改號"
            for a in aux if clashes(a.stem)]


def _aux_report(aux: List[AuxFile], pat: "re.Pattern") -> List[str]:
    """附屬文件內文或檔名含舊號字面的位置（只報告）。"""
    report: List[str] = []
    for item in aux:
        if pat.search(item.path.name):
            report.append(f"{item.path.name}（檔名）")
        report.extend(f"{item.stem}:{n}" for n, line in enumerate(item.text.splitlines(), 1)
                      if pat.search(line))
    return report


def _check_new_id(deps: SimpleNamespace, old_id: str, new_id: str) -> List[str]:
    """新號限制：格式合法、只換序號（版本前綴、波次、層級與父號不變）。"""
    old_m, new_m = deps.id_re.match(old_id), deps.id_re.match(new_id)
    if not old_m or old_m.group(4):
        return [f"舊號 {old_id} 格式不符（須為 <版本>-W<波次>-<序號>）"]
    if not new_m or new_m.group(4):
        return [f"新號 {new_id} 格式不符（須為 <版本>-W<波次>-<序號>，不含 slug）"]
    if old_id == new_id:
        return ["新號與舊號相同"]
    if old_m.group(1, 2) != new_m.group(1, 2):
        return [f"只能換序號：版本前綴與波次須相同（舊 {old_id}、新 {new_id}）"]
    old_parts, new_parts = old_m.group(3).split("."), new_m.group(3).split(".")
    if len(old_parts) != len(new_parts) or old_parts[:-1] != new_parts[:-1]:
        return [f"只能換序號：層級與父號須相同，僅最後一段可變（舊 {old_id}、新 {new_id}）"]
    return []


def _has_feat_branch(deps: SimpleNamespace, ticket_id: str) -> bool:
    """該票是否已有 feat/<票號> 分支（worktree 必帶該分支）。"""
    ref = f"refs/heads/feat/{ticket_id}"
    result = subprocess.run(
        ["git", "-C", str(deps.state_root()), "rev-parse", "-q", "--verify", ref],
        capture_output=True, text=True,
    )
    return result.returncode == 0


def _check_family_state(deps: SimpleNamespace, family: List[TicketFile]) -> List[str]:
    """本票與全部子孫：in_progress 或已有 feat 分支者拒絕，逐張列出原因。"""
    reasons: List[str] = []
    for ticket in family:
        if ticket.fm.get("status") == "in_progress":
            reasons.append(f"{ticket.stem} 狀態為 in_progress，拒絕改號")
        try:
            has_branch = _has_feat_branch(deps, ticket.stem)
        except OSError as exc:
            reasons.append(f"{ticket.stem} 無法確認 feat 分支是否存在（{exc}），拒絕改號")
            continue
        if has_branch:
            reasons.append(f"{ticket.stem} 已有分支 feat/{ticket.stem}，拒絕改號")
    return reasons


def _check_duplicates(root: Path, family: List[TicketFile]) -> List[str]:
    """舊號或子孫號對應兩個以上票檔時拒絕：全部改成同一新號只會讓撞號與引用一起搬過去。

    兩個 clone 撞號後其中一方搬過版本，兩檔路徑不同，合併時 git 不報衝突。
    """
    paths: Dict[str, List[str]] = {}
    for ticket in family:
        paths.setdefault(ticket.stem, []).append(str(ticket.path.relative_to(root)))
    return [
        f"{stem} 有 {len(found)} 個票檔，無法判定要改哪一張：{'、'.join(found)}；"
        "處置見 .claude/README.md〈多個 clone 同時建票〉處置第 2 項"
        for stem, found in paths.items() if len(found) > 1
    ]


def _check_occupied(tickets: List[TicketFile], mapping: Dict[str, str]) -> List[str]:
    """新號與連帶新子號不得已有票檔，也不得出現在任一票的 previous_ids。"""
    stems = {t.stem for t in tickets}
    previous = {str(p) for t in tickets for p in _as_list(t.fm.get("previous_ids"))}
    reasons = []
    for new_stem in mapping.values():
        if new_stem in stems:
            reasons.append(f"新號 {new_stem} 已有票檔")
        elif new_stem in previous:
            reasons.append(f"新號 {new_stem} 已出現在某票的 previous_ids（曾被使用）")
    return reasons


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _rewrite_field(value: Any, is_list: bool, mapping: Dict[str, str], pat: "re.Pattern") -> Any:
    """依對照表改寫一個關聯欄位值；型別不符且含舊號字面時丟 ValueError（無法安全改寫）。"""
    if value is None:
        return value
    if is_list and isinstance(value, list):
        return [_rewrite_scalar(item, mapping, pat) for item in value]
    if not is_list and not isinstance(value, (list, dict)):
        return _rewrite_scalar(value, mapping, pat)
    if pat.search(str(value)):
        raise ValueError(f"型別 {type(value).__name__} 不合預期且含舊號字面")
    return value


def _rewrite_scalar(item: Any, mapping: Dict[str, str], pat: "re.Pattern") -> Any:
    if isinstance(item, str):
        if item in mapping:
            return mapping[item]
        if pat.search(item):
            raise ValueError(f"字串 {item!r} 含舊號字面但不完全等於舊號，無法安全改寫")
        return item
    if pat.search(str(item)):
        raise ValueError(f"非字串值 {item!r} 含舊號字面")
    return item


def _rewrite_frontmatter(
    ticket: TicketFile, mapping: Dict[str, str], pat: "re.Pattern",
) -> "tuple[Dict[str, Any], List[str]]":
    """回傳 (新 frontmatter, 改動欄位名)；型別問題以 ValueError 帶欄位名往上丟。"""
    new_fm = dict(ticket.fm)
    changed: List[str] = []
    for name, is_list in [(f, True) for f in LIST_REF_FIELDS] + [(f, False) for f in SCALAR_REF_FIELDS]:
        if name not in new_fm:
            continue
        try:
            new_value = _rewrite_field(new_fm[name], is_list, mapping, pat)
        except ValueError as exc:
            raise ValueError(f"{ticket.stem} 的 {name}：{exc}") from exc
        if new_value != new_fm[name]:
            new_fm[name] = new_value
            changed.append(name)
    if ticket.stem in mapping:
        previous = new_fm.get("previous_ids")
        if previous is not None and not isinstance(previous, list):
            raise ValueError(f"{ticket.stem} 的 previous_ids 不是清單")
        new_fm["id"] = mapping[ticket.stem]
        new_fm["previous_ids"] = [*(previous or []), ticket.stem]
        changed.extend(["id", "previous_ids"])
    return new_fm, changed


def _render(deps: SimpleNamespace, fm: Dict[str, Any], body: str) -> str:
    """序列化方式同 save_ticket（frontmatter 重新 dump、body 原樣接上）。"""
    dumped = deps.yaml.dump(
        fm, allow_unicode=True, default_flow_style=False, sort_keys=False, width=1000)
    content = f"---\n{dumped}---\n\n{body}"
    return content if content.endswith("\n") else content + "\n"


def _build_ops(
    deps: SimpleNamespace, tickets: List[TicketFile], mapping: Dict[str, str], pat: "re.Pattern",
) -> List[FileOp]:
    ops: List[FileOp] = []
    problems: List[str] = []
    for ticket in tickets:
        try:
            new_fm, changed = _rewrite_frontmatter(ticket, mapping, pat)
        except ValueError as exc:
            problems.append(str(exc))
            continue
        if not changed:
            continue
        dst = ticket.path.with_name(f"{mapping[ticket.stem]}.md") if ticket.stem in mapping else ticket.path
        ops.append(FileOp(ticket.path, dst, ticket.text, _render(deps, new_fm, ticket.body), changed))
    if problems:
        raise RenameRefused([f"關聯欄位無法安全改寫：{p}" for p in problems])
    return ops


def _frontmatter_end(lines: List[str]) -> int:
    """第二條 --- 的索引；沒有 frontmatter 回 -1。"""
    for index in range(1, len(lines)):
        if lines[index].rstrip() == "---":
            return index
    return -1


def _scan_lines(text: str, pat: "re.Pattern") -> List[int]:
    """內文與 discovered_during／chain 內含舊號字面的行號（1 起算）。"""
    lines = text.splitlines()
    end = _frontmatter_end(lines)
    hits: List[int] = []
    key = None
    for index, line in enumerate(lines):
        if 0 < index < end:
            if line and not line[0].isspace() and not line.startswith("-") and ":" in line:
                key = line.split(":", 1)[0]
            if key in REPORT_ONLY_FRONTMATTER_FIELDS and pat.search(line):
                hits.append(index + 1)
        elif index > end and pat.search(line):
            hits.append(index + 1)
    return hits


def _build_report(
    tickets: List[TicketFile], ops: List[FileOp], mapping: Dict[str, str], pat: "re.Pattern",
) -> List[str]:
    """以改寫後的最終內容掃描，列 `<票號>:<行號>`。"""
    final_text = {op.src: op.new_text for op in ops}
    report: List[str] = []
    for ticket in tickets:
        text = final_text.get(ticket.path, ticket.text)
        ticket_id = mapping.get(ticket.stem, ticket.stem)
        report.extend(f"{ticket_id}:{line}" for line in _scan_lines(text, pat))
    return report


def _scan_json_mentions(root: Path, pat: "re.Pattern") -> List[str]:
    """dispatch-active.json 與 pending handoff 含舊號的檔案相對路徑（只警告）。"""
    found: List[str] = []
    for glob in WARN_JSON_GLOBS:
        for path in sorted(root.glob(glob)):
            try:
                if pat.search(path.read_text(encoding="utf-8")):
                    found.append(str(path.relative_to(root)))
            except OSError as exc:
                sys.stderr.write(f"[WARNING] 無法讀取 {path}：{exc}\n")
    return found


def _build_plan(deps: SimpleNamespace, old_id: str, new_id: str) -> Plan:
    """全部檢查與全部新內容的計算；任一檢查未過丟 RenameRefused，不寫任何檔。"""
    reasons = _check_new_id(deps, old_id, new_id)
    if reasons:
        raise RenameRefused(reasons)
    tickets, aux = _load_tickets(deps)
    reasons = _check_aux_names(aux, old_id, new_id)
    if reasons:
        raise RenameRefused(reasons)
    family = [t for t in tickets if t.stem == old_id or t.stem.startswith(old_id + ".")]
    if not any(t.stem == old_id for t in family):
        raise RenameRefused([f"找不到票 {old_id}"])
    mapping = {t.stem: new_id + t.stem[len(old_id):] for t in family}
    reasons = (_check_duplicates(deps.state_root(), family)
               + _check_family_state(deps, family) + _check_occupied(tickets, mapping))
    if reasons:
        raise RenameRefused(reasons)
    # 左邊界只排除會構成另一個版本號的前綴（前一字元是數字，或前面是「數字加點」）
    pat = re.compile(r"(?<!\d)(?<!\d\.)" + re.escape(old_id) + r"(?!\d)")
    ops = _build_ops(deps, tickets, mapping, pat)
    ops.sort(key=lambda op: op.src.stem != old_id)  # 根票排第一，供提交取主票
    return Plan(
        old_id, new_id, ops, len(family),
        _build_report(tickets, ops, mapping, pat) + _aux_report(aux, pat),
        _scan_json_mentions(deps.state_root(), pat), pat,
    )


def _rollback(deps: SimpleNamespace, written: List[FileOp], unlinked: List[FileOp]) -> List[str]:
    """寫入中途失敗的回復；回傳回復不了的項目（空表示完整回復）。"""
    failures: List[str] = []
    for op in written:
        try:
            if op.dst == op.src:
                deps.write_text(op.src, op.orig)
            else:
                op.dst.unlink(missing_ok=True)
        except OSError as exc:
            failures.append(f"{op.dst}（{exc}）")
    for op in unlinked:
        try:
            deps.write_text(op.src, op.orig)
        except OSError as exc:
            failures.append(f"{op.src}（{exc}）")
    return failures


def _lock_all(stack: ExitStack, deps: SimpleNamespace, ops: List[FileOp]) -> Optional[str]:
    """來源檔與新檔路徑全部上鎖（依路徑排序）；取鎖失敗回錯誤訊息。"""
    for path in sorted({p for op in ops for p in (op.src, op.dst)}, key=str):
        try:
            stack.enter_context(deps.file_lock(path))
        except Exception as exc:
            return f"無法取得 {path.name} 的鎖（{type(exc).__name__}: {exc}），中止（零寫入）"
    return None


def _find_late_references(deps: SimpleNamespace, ops: List[FileOp], pat: "re.Pattern") -> List[str]:
    """上鎖後重掃 ops 以外的票檔，找出檢查後才出現的關聯欄位引用（含新建的票）。"""
    known = {op.src for op in ops}
    found: List[str] = []
    for path in deps.iter_files():
        if path in known:
            continue
        try:
            text = path.read_text(encoding="utf-8")
            if not _has_frontmatter_marker(text):
                continue  # 附屬文件沒有關聯欄位
            fm, _body = deps.parse_frontmatter(text)
        except Exception as exc:
            found.append(f"{path.name} 無法解析（{type(exc).__name__}）")
            continue
        fm = fm if isinstance(fm, dict) else {}
        found.extend(f"{path.stem} 的 {name}" for name in (*LIST_REF_FIELDS, *SCALAR_REF_FIELDS)
                     if pat.search(str(fm.get(name))))
    return found


def _verify_unchanged(deps: SimpleNamespace, ops: List[FileOp], pat: "re.Pattern") -> Optional[str]:
    """鎖內確認：ops 的檔未被改動、新檔路徑未被占用、ops 以外沒有新出現的引用。"""
    for op in ops:
        if op.src.read_text(encoding="utf-8") != op.orig:
            return f"{op.src.name} 在檢查後被他方改動，中止（零寫入）"
        if op.dst != op.src and op.dst.exists():
            return f"{op.dst.name} 在檢查後已出現，中止（零寫入）"
    late = _find_late_references(deps, ops, pat)
    if late:
        return f"檢查後出現新的舊號引用，中止（零寫入）：{'; '.join(late)}"
    return None


def _uncommitted_error(deps: SimpleNamespace, ops: List[FileOp]) -> Optional[str]:
    """將被改寫或改名的票檔有未提交內容（已修改、已暫存、未入庫）或 git 查詢失敗時回錯誤訊息。

    只查 ops 的來源檔；其他檔的未提交內容不影響，也不會進 rename 的提交。
    """
    paths = sorted({str(op.src) for op in ops})
    try:
        result = subprocess.run(
            # 明示 untracked：使用者設定 status.showUntrackedFiles=no 時仍要列出未入庫的票檔
            ["git", "-C", str(deps.state_root()), "status", "--porcelain",
             "--untracked-files=all", "--", *paths],
            capture_output=True, text=True,
        )
    except OSError as exc:
        return f"git 查詢失敗（{type(exc).__name__}: {exc}），無法確認票檔已提交，拒絕改號（零寫入）"
    if result.returncode != 0:
        return (f"git 查詢失敗（結束碼 {result.returncode}：{result.stderr.strip()}），"
                "無法確認票檔已提交，拒絕改號（零寫入）")
    names = [Path(line[3:].split(" -> ")[-1].strip('"')).name
             for line in result.stdout.splitlines() if line.strip()]
    if names:
        return f"以下票檔有未提交內容，請先提交後重跑（零寫入）：{', '.join(names)}"
    return None


def _apply(deps: SimpleNamespace, ops: List[FileOp], pat: "re.Pattern") -> Optional[str]:
    """上鎖、鎖內重新驗證，再寫入；失敗回復並回傳錯誤訊息。

    KeyboardInterrupt 等 BaseException 同樣先回復，再重新拋出原例外。
    """
    written: List[FileOp] = []
    unlinked: List[FileOp] = []
    with ExitStack() as stack:
        error = (_lock_all(stack, deps, ops) or _verify_unchanged(deps, ops, pat)
                 or _uncommitted_error(deps, ops))
        if error:
            return error
        try:
            # 先記錄再動作：中斷落在兩者之間時該檔仍會被回復（回復可重複執行）
            for op in ops:
                written.append(op)
                deps.write_text(op.dst, op.new_text)
            for op in ops:
                if op.dst != op.src:
                    unlinked.append(op)
                    op.src.unlink()
        except BaseException as exc:
            failures = _rollback(deps, written, unlinked)
            if not isinstance(exc, Exception):
                if failures:
                    sys.stderr.write(f"[ERROR] 中斷後以下檔案回復失敗，請手動檢查：{failures}\n")
                raise
            tail = f"；以下檔案回復失敗，請手動檢查：{failures}" if failures else "；已完整回復"
            return f"寫入中途失敗（{type(exc).__name__}: {exc}）{tail}"
    return None


def _print_dry_run(plan: Plan) -> None:
    print(f"[DRY-RUN] 改號 {plan.old_id} → {plan.new_id}（含子孫共 {plan.family_size} 張），預計改動：")
    for op in plan.ops:
        action = f"{op.src.name} → {op.dst.name}" if op.dst != op.src else op.src.name
        print(f"  {action}：{', '.join(op.changes)}")


def _print_report(plan: Plan) -> None:
    if plan.report:
        print("[INFO] 以下位置仍含舊號字面（內文、discovered_during、chain 不改寫，請自行判斷）：")
        for entry in plan.report:
            print(f"  {entry}")
    for name in plan.json_warnings:
        print(f"[警告] {name} 含舊號 {plan.old_id}（不改寫，請自行處理）")


def _commit(deps: SimpleNamespace, plan: Plan) -> bool:
    """所有改動併成單一隔離提交；回傳 True 表提交最終失敗。"""
    paths = [str(op.dst) for op in plan.ops if op.dst.exists()]
    paths.extend(str(op.src) for op in plan.ops if op.src != op.dst)
    return deps.commit("rename", paths, ticket_id=plan.new_id, section="id", operation="rename")


def execute_rename(args: argparse.Namespace, version: str) -> int:
    """執行 ticket track rename <舊號> <新號>。

    Returns:
        0 成功；1 檢查未過或寫入失敗（工作區未留半套）；
        EXIT_AUTO_COMMIT_FAILED（75）檔案已寫入但提交最終失敗。
    """
    deps = _load_deps()
    if deps is None:
        return EXIT_FAILED
    try:
        plan = _build_plan(deps, args.old_id, args.new_id)
    except RenameRefused as refused:
        for reason in refused.reasons:
            print(f"[ERROR] {reason}")
        return EXIT_FAILED
    if getattr(args, "dry_run", False):
        _print_dry_run(plan)
        _print_report(plan)
        uncommitted = _uncommitted_error(deps, plan.ops)
        if uncommitted:
            print(f"[ERROR] {uncommitted}")
            return EXIT_FAILED
        return 0
    error = _apply(deps, plan.ops, plan.pattern)
    if error:
        print(f"[ERROR] {error}")
        return EXIT_FAILED
    print(f"[OK] 已改號 {plan.old_id} → {plan.new_id}（含子孫共 {plan.family_size} 張，"
          f"改動檔案 {len(plan.ops)} 個）")
    _print_report(plan)
    return deps.exit_commit_failed if _commit(deps, plan) else 0
