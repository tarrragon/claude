"""
5W1H 欄位操作模組

責任：處理 Ticket 的 5W1H 欄位（who, what, when, where, why, how）
- 通用欄位讀取：execute_get_field
- 通用欄位設定：execute_set_field
- 12 個欄位包裝器（向後相容）

設計原則：DRY（不重複原則）
- 原始 track.py 有 12 個重複函式（95% 重複代碼）
- 本模組提供 2 個通用函式，減少代碼重複率至 5%
- 使用包裝層維持向後相容的 API
"""
# 防止直接執行此模組
if __name__ == "__main__":
    from ..lib.messages import print_not_executable_and_exit
    print_not_executable_and_exit()



import argparse
import logging
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from ticket_system.lib.list_args import (
    expand_list_arg,
    pipe_separated_items,
    pipe_separator_hint,
)
from ticket_system.lib import git_utils, ticket_loader
from ticket_system.lib.constants import (
    STATUS_PENDING,
    STATUS_IN_PROGRESS,
    STATUS_COMPLETED,
    STATUS_BLOCKED,
)
from ticket_system.lib.file_lock import file_lock
from ticket_system.lib.precondition import require_in_progress
from ticket_system.lib.messages import (
    ErrorEnvelope,
    ErrorMessages,
    InfoMessages,
    format_error,
    format_info,
    format_warning,
)
from ticket_system.lib.command_lifecycle_messages import (
    CreateMessages,
    FieldsMessages,
)
from ticket_system.lib.ticket_loader import get_ticket_path
from ticket_system.lib.who_history import record_who_change
from ticket_system.lib.scope_sync_hint import print_scope_sync_hint, read_scope_value
from ticket_system.lib.ticket_ops import (
    load_and_validate_ticket,
    resolve_ticket_path,
    check_reverse_source_conflict,
)
from ticket_system.commands.track_set_acceptance import _strip_checkbox_prefix


DICT_FIELD_SUBKEY: Dict[str, str] = {
    "who": "current",
    "where": "layer",
    "how": "strategy",
}
"""dict 型欄位與主要子欄位的對應表。

Why: set-who/set-where/set-how 應僅更新子欄位（current/layer/strategy），
保留 dict 其他 key（history/files/task_type）；原實作直接覆寫整個 dict 為 string，
導致後續 dict.get 操作 AttributeError。

How to apply: execute_set_field 依此表分流 dict 與 string 欄位的寫入邏輯。
"""


_DICT_FIELD_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "who": {"current": "pending", "history": {}},
    "where": {"layer": "待定義", "files": []},
    "how": {"task_type": "Implementation", "strategy": "待定義"},
}


def _build_dict_field(field_name: str, subkey: str, new_value: Any) -> Dict[str, Any]:
    """為降級（原值已被壓扁為 string）/ 初始化場景重建完整 dict 結構。"""
    result = {k: v for k, v in _DICT_FIELD_DEFAULTS[field_name].items()}
    result[subkey] = new_value
    return result


def _has_extension(item: str) -> bool:
    """最後一段是否帶副檔名。

    點號位於段首不算（`framework/.claude` 的 `.claude` 是隱藏目錄名而非
    `claude` 的副檔名），否則所有 dotfile 形態的層級描述都會被誤判為路徑。
    """
    last = item.rsplit("/", 1)[-1]
    return "." in last[1:]


def _exists_in_repo(item: str) -> bool:
    """項目是否為 repo 內實際存在的檔案或目錄；解析失敗一律回 False。

    比對前先剝離 `::read`/`::write` 讀寫意圖後綴（`field-semantics.md`
    〈where.files 宣告語意〉），否則帶標記的合法路徑（如 `CLAUDE.md::read`）
    會因為 repo 內不存在字面上帶 `::read` 的檔案而誤判為不存在。
    """
    try:
        from ticket_system.lib.file_conflict import parse_file_intent
        from ticket_system.lib.paths import get_project_root

        path, _ = parse_file_intent(item)
        return (get_project_root() / path).exists()
    except Exception:
        # 專案根解析失敗不得使判定崩潰——退回字面啟發式即可
        return False


def _looks_like_path(item: str) -> bool:
    """單一項目是否為檔案系統路徑（非架構層級描述）。

    無斜線的根層項目（如 `CLAUDE.md`）另立分支判定：單看副檔名不足以
    判定——`v1.0`、`N/A` 之類的描述文字也可能含句點——故額外要求該項確實
    存在於 repo 根層，兩條件皆成立才視為路徑，避免描述型輸入重新落入
    files（見 `_parse_where_path_entries` docstring 記載的舊事故）。
    """
    if any(ch.isspace() for ch in item):
        return False
    if "/" not in item:
        return _has_extension(item) and _exists_in_repo(item)
    return item.endswith("/") or _has_extension(item) or _exists_in_repo(item)


def _parse_where_path_entries(value: Any) -> Optional[list]:
    """解析 set-where 輸入值為路徑清單；非路徑型輸入回傳 None。

    Why: agent-dispatch-validation-hook 以 where.files 為 scope source of truth
    （L3 純 .claude/ 覆蓋），set-where 僅寫 where.layer 會讓 files 保留 stale 值，
    導致 dispatch 誤擋。

    路徑判定要求每個逗號分隔項目不含空白，且看起來像檔案系統路徑：含 `/`
    的項目再看副檔名 / 尾隨 `/` / 在 repo 內實際存在其一；無 `/` 的根層項目
    （如 "CLAUDE.md"）額外要求副檔名與 repo 內實際存在兩者皆成立，見
    `_looks_like_path` 分支說明。

    - 全為路徑（如 ".claude/hooks/,src/core/x.js,CLAUDE.md"）→ 回傳清單，
      同步 where.files
    - 任一項不符（如 "Domain Layer"、"Presentation/UI"、"N/A"）→ 回傳 None，
      僅更新 layer 描述（整份清單一起退回，不是逐項濾除單一項）

    **為何只看「含 /」不夠**（2026-08-11 修正）：架構層級描述本身就可能含
    斜線——`Presentation/UI`、`Domain/Application layer`、`N/A`、
    `framework/.claude` 皆是。舊判定把它們當路徑，結果是 layer 完全寫不進去、
    描述文字反而進了 where.files，正是本函式要避免的 dispatch hook
    has_other=True 污染，只是換個方向發生。

    存在性檢查用於補副檔名與尾隨 `/` 都沒有的目錄路徑（如 `.claude/hooks`）：
    這類與 `Presentation/UI` 在字面上無法區分，只能問檔案系統。查不到時
    退回描述型，代價是使用者需補尾隨 `/`——比誤把層級描述塞進 files 輕。
    """
    entries = [item.strip() for item in str(value).split(",") if item.strip()]
    if entries and all(_looks_like_path(item) for item in entries):
        return entries
    return None


def _sync_where_files(where_dict: Dict[str, Any], new_value: Any) -> Optional[list]:
    """路徑型 set-where 輸入同步寫入 where.files；回傳同步後清單或 None（未同步）。"""
    path_entries = _parse_where_path_entries(new_value)
    if path_entries is not None:
        where_dict["files"] = path_entries
    return path_entries


def _apply_hook_template_to_ticket(ticket: Dict[str, Any], files: Optional[list]) -> bool:
    """依 set-where 寫入的 files 追加或撤回 hook acceptance 模板。

    觸及 hook 本體且票型適用時追加；否則撤回仍未填寫的模板條目。
    回傳是否觸及（呼叫端據此在鎖外印出提醒）。
    """
    from ticket_system.commands.create import (
        _load_hook_protection_checker,
        apply_hook_acceptance_template,
        withdraw_unfilled_hook_templates,
    )

    how_field = ticket.get("how")
    how_strategy = str(how_field.get("strategy") or "") if isinstance(how_field, dict) else ""
    new_acceptance, touches = apply_hook_acceptance_template(
        files or [], ticket.get("acceptance"), how_strategy, ticket_type=ticket.get("type")
    )
    if touches:
        ticket["acceptance"] = new_acceptance
    elif _load_hook_protection_checker() is not None:
        # checker 不可用時的「未觸及」不代表真的未觸及，故不撤回
        kept, removed = withdraw_unfilled_hook_templates(ticket.get("acceptance"))
        if removed:
            ticket["acceptance"] = kept
            print(
                "[INFO] where.files 不觸及 hook 範圍或票型不適用，"
                f"已撤回未填的 hook 驗收範本 {removed} 條"
            )
    return touches


def _warn_hook_inventory_format(ticket: Dict[str, Any], strategy: str) -> None:
    """hook 類票寫入 how.strategy 後，盤點表格式不符 gate 時寫 stderr 警告（不阻擋）。

    適用條件是 gate 的 requires_hook_evidence。
    """
    from ticket_system.commands.create import (
        _load_hook_protection_checker,
        describe_path_inventory_problem,
    )

    checker = _load_hook_protection_checker()
    if checker is None:
        return
    if not checker.requires_hook_evidence(ticket, logging.getLogger(__name__)):
        return
    problem = describe_path_inventory_problem(checker, strategy)
    if problem:
        sys.stderr.write(problem)


def _get_str_arg(args: argparse.Namespace, name: str) -> Optional[str]:
    """安全讀取可選 CLI flag 的字串值。

    僅接受字串型別；None 與非字串（含測試替身 Mock 未顯式設定時自動生成的屬性）
    一律視為未提供，避免誤判觸發子欄位寫入分支（讓既有以 Mock() 建構 args 的
    測試無需逐一補設新 flag 屬性仍可通過）。
    """
    value = getattr(args, name, None)
    return value if isinstance(value, str) else None


def _parse_comma_list(value: str) -> list:
    """將逗號分隔字串解析為去除前後空白後的清單（供 --files 明確輸入使用）。"""
    return [item.strip() for item in value.split(",") if item.strip()]


def _check_strategy_drop(
    args: argparse.Namespace, ticket: Dict[str, Any], new_strategy: Any
) -> tuple:
    """進行中票改寫 how.strategy 刪掉既有句子時要求 --confirm-drop。

    須在改寫 ticket["how"] 之前呼叫。回傳 (refused, confirmed_drop)：refused 為真時
    呼叫端不得寫入；confirmed_drop 為 (理由, 被刪句子)，無刪句時為 None。
    """
    if ticket.get("status") != "in_progress":
        return False, None
    from ticket_system.lib import overwrite_guard

    how = ticket.get("how")
    old_strategy = how.get("strategy") if isinstance(how, dict) else how
    items = overwrite_guard.dropped_sentences(old_strategy, new_strategy)
    reason = overwrite_guard.normalize_reason(getattr(args, "confirm_drop", None))
    if overwrite_guard.refuse_unconfirmed_drop(args.ticket_id, "set-how", items, reason):
        return True, None
    return False, (reason, items) if items else None


def _record_strategy_drop(ticket: Dict[str, Any], confirmed_drop: Optional[tuple]) -> None:
    """寫檔前把刪句紀錄併入 body，使紀錄與欄位改動同一次提交。"""
    if not confirmed_drop:
        return
    from ticket_system.lib import overwrite_guard

    ticket["_body"] = overwrite_guard.append_contract_record(
        ticket.get("_body", ""), "set-how", *confirmed_drop
    )


def _log_strategy_drop(ticket_id: str, confirmed_drop: Optional[tuple]) -> None:
    if not confirmed_drop:
        return
    from ticket_system.lib import overwrite_guard

    overwrite_guard.write_overwrite_log(ticket_id, "set-how", len(confirmed_drop[1]), confirmed=True)


def _execute_set_dict_subfields(
    args: argparse.Namespace,
    version: str,
    field_name: str,
    subfields: Dict[str, Any],
) -> int:
    """設定 dict 型欄位（who/where/how）的個別子欄位。

    與 execute_set_field 的整體覆寫（位置參數 value）路徑互補：呼叫端偵測到至少一個
    子欄位 flag 被提供時才呼叫本函式。若 value 同時提供，先套用至 DICT_FIELD_SUBKEY
    定義的主要子欄位，subfields 隨後逐一覆寫（顯式 flag 優先於位置參數）。

    Args:
        subfields: 子欄位名稱 -> 使用者提供值，僅含已提供（非 None）的項目
    """
    value = getattr(args, "value", None)

    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        ticket, error = load_and_validate_ticket(version, args.ticket_id)
        if error:
            return 1

        confirmed_drop = None
        new_strategy = subfields.get("strategy", value)
        if field_name == "how" and new_strategy is not None:
            refused, confirmed_drop = _check_strategy_drop(args, ticket, new_strategy)
            if refused:
                return 1

        subkey = DICT_FIELD_SUBKEY[field_name]
        existing = ticket.get(field_name)
        prior_files = read_scope_value(ticket, "where.files")
        prior_files = list(prior_files) if isinstance(prior_files, list) else prior_files
        working = dict(existing) if isinstance(existing, dict) else dict(_DICT_FIELD_DEFAULTS[field_name])

        if field_name == "who":
            new_current = subfields.get("current", value)
            if new_current is not None:
                record_who_change(working, new_current)

        applied: Dict[str, Any] = {}
        if value is not None:
            working[subkey] = value
            applied[subkey] = value
        for key, val in subfields.items():
            working[key] = val
            applied[key] = val

        ticket[field_name] = working
        ticket_type = ticket.get("type")
        hook_touched = field_name == "where" and "files" in applied and (
            _apply_hook_template_to_ticket(ticket, applied["files"])
        )

        _record_strategy_drop(ticket, confirmed_drop)
        ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
        ticket_loader.save_ticket(ticket, ticket_path)
        _log_strategy_drop(args.ticket_id, confirmed_drop)
        commit_failed = git_utils.commit_ticket_md_reporting(
            f"set-{field_name}", str(ticket_path), args.ticket_id,
            "where.files" if field_name == "where" and "files" in applied else field_name,
            operation=f"set-{field_name}",
        )

    print(format_info(InfoMessages.FIELD_UPDATED, ticket_id=args.ticket_id, field_name=field_name))
    for key, val in applied.items():
        display = ", ".join(val) if isinstance(val, list) else val
        print(f"   {key}: {display}")
    if hook_touched:
        from ticket_system.commands.create import print_hook_ticket_reminder

        print_hook_ticket_reminder()
    if field_name == "how" and "strategy" in applied:
        _warn_hook_inventory_format(ticket, applied["strategy"])

    # 目錄級 where.files 宣告 WARNING（PC-BAL-040）：--files 子欄位路徑不經過
    # execute_set_field 的 _sync_where_files 啟發式，需在此另行檢查。
    if field_name == "where" and "files" in applied:
        from ticket_system.lib.field_validators import (
            directory_declaration_warnings,
            missing_where_paths,
        )
        from ticket_system.lib.paths import get_project_root

        for warning in directory_declaration_warnings(applied["files"], ticket_type):
            print(warning)
        for missing in missing_where_paths(get_project_root(), applied["files"]):
            print(format_warning(CreateMessages.WHERE_PATH_NOT_FOUND_WARNING, path=missing))
        print_scope_sync_hint(ticket, "where.files", args.ticket_id, prior_files)
        _print_no_write_entry_hint(ticket_type, applied["files"])
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def _print_no_write_entry_hint(ticket_type: Optional[str], files: List[str]) -> None:
    """以寫入後的 where.files 判定是否無寫入條目，有則輸出提示。"""
    from ticket_system.lib.file_conflict import no_write_entry_hint

    hint = no_write_entry_hint({"type": ticket_type, "where": {"files": files}})
    if hint:
        print(hint)


def execute_get_field(
    args: argparse.Namespace,
    version: str,
    field_name: Optional[str] = None,
) -> int:
    """
    通用欄位讀取函式

    支援讀取任意 Ticket 欄位（who, what, when, where, why, how 等）

    Args:
        args: 命令行參數
            - ticket_id: Ticket ID
            - field: 欄位名稱（可選，若無則使用 field_name 參數）
        version: 版本號
        field_name: 欄位名稱（若提供，優先於 args.field）

    Returns:
        int: 0 表示成功，1 表示失敗

    使用場景：
        - ticket track who <ticket-id>
        - ticket track what <ticket-id>
        - ticket track when <ticket-id>
        - ticket track where <ticket-id>
        - ticket track why <ticket-id>
        - ticket track how <ticket-id>
    """
    ticket, error = load_and_validate_ticket(version, args.ticket_id)
    if error:
        return 1

    # 決定欄位名稱（優先使用參數傳入，否則從 args 中取得）
    actual_field_name = field_name or getattr(args, "field", None)
    if not actual_field_name:
        print(format_error(ErrorMessages.MISSING_FIELD_NAME))
        return 1

    # 檢查欄位是否存在
    if actual_field_name not in ticket:
        print(format_error(ErrorMessages.FIELD_NOT_FOUND, ticket_id=args.ticket_id, field_name=actual_field_name))
        return 1

    # 取得欄位值
    value = ticket.get(actual_field_name, "?")

    # 格式化顯示
    if isinstance(value, dict):
        # 如果是字典，取得 'current' 欄位或直接顯示
        if "current" in value:
            display_value = value.get("current", "?")
        else:
            display_value = str(value)
    else:
        display_value = str(value) if value is not None else "?"

    print(f"{actual_field_name.capitalize()}{FieldsMessages.FIELD_VALUE_SEPARATOR}{display_value}")
    return 0


def execute_set_field(
    args: argparse.Namespace,
    version: str,
    field_name: Optional[str] = None,
) -> int:
    """
    通用欄位設定函式

    支援更新 5W1H 欄位（who, what, when, where, why, how）

    Args:
        args: 命令行參數
            - ticket_id: Ticket ID
            - value: 新欄位值
            - field: 欄位名稱（可選，若無則使用 field_name 參數）
        version: 版本號
        field_name: 欄位名稱（若提供，優先於 args.field）

    Returns:
        int: 0 表示成功，1 表示失敗

    使用場景：
        - ticket track set-who <ticket-id> <value>
        - ticket track set-what <ticket-id> <value>
        - ticket track set-when <ticket-id> <value>
        - ticket track set-where <ticket-id> <value>
        - ticket track set-why <ticket-id> <value>
        - ticket track set-how <ticket-id> <value>
    """
    # file_lock 包圍 load → modify → save，消除 logical race。
    # Lock target 用 get_ticket_path 計算路徑（不依賴 load 後的 _path）。
    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        ticket, error = load_and_validate_ticket(version, args.ticket_id)
        if error:
            return 1

        # 決定欄位名稱（優先使用參數傳入，否則從 args 中取得）
        actual_field_name = field_name or getattr(args, "field", None)
        if not actual_field_name:
            print(format_error(ErrorMessages.MISSING_FIELD_NAME))
            return 1

        # 取得新值
        new_value = args.value

        # 範圍欄位同步提示：寫入前記下原值（where 以 files 為準，需複製避免被就地改寫）
        scope_key = "where.files" if actual_field_name == "where" else actual_field_name
        prior_scope = read_scope_value(ticket, scope_key)
        if isinstance(prior_scope, list):
            prior_scope = list(prior_scope)

        confirmed_drop = None
        if actual_field_name == "how":
            refused, confirmed_drop = _check_strategy_drop(args, ticket, new_value)
            if refused:
                return 1

        # 更新欄位：dict 型欄位僅更新子欄位
        synced_files: Optional[list] = None
        if actual_field_name in DICT_FIELD_SUBKEY:
            subkey = DICT_FIELD_SUBKEY[actual_field_name]
            existing = ticket.get(actual_field_name)
            if not isinstance(existing, dict):
                # 原值已被壓扁為 string：重建完整結構，主要子欄位先取預設值，
                # 是否寫入 new_value 由下方路徑型判定決定。
                existing = _build_dict_field(
                    actual_field_name, subkey, _DICT_FIELD_DEFAULTS[actual_field_name][subkey]
                )
            # 修復：set-where 路徑型輸入同步更新 where.files，
            # 維持 layer/files 一致（dispatch hook 消費契約）
            if actual_field_name == "where":
                synced_files = _sync_where_files(existing, new_value)
            # 路徑型輸入只餵 files，不寫 layer（2026-08-10 定案）：layer 語意是
            # 架構層級（Domain / Application / Infrastructure / Presentation），
            # 塞入逗號串接的檔案清單會使該欄位失去意義，且操作者不會察覺——CLI
            # 回報只顯示 files 已同步。既成代價：god_ticket_scale_checker 因
            # layer 已有誤填樣本而整個放棄層級跨度指標。要設定 layer 請用
            # --layer 子欄位旗標（execute_set_where 的子欄位路徑）。
            if synced_files is None:
                if actual_field_name == "who":
                    record_who_change(existing, new_value)
                existing[subkey] = new_value
            ticket[actual_field_name] = existing
        else:
            ticket[actual_field_name] = new_value

        hook_touched = actual_field_name == "where" and synced_files is not None and (
            _apply_hook_template_to_ticket(ticket, synced_files)
        )

        # 儲存
        _record_strategy_drop(ticket, confirmed_drop)
        ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
        ticket_loader.save_ticket(ticket, ticket_path)
        _log_strategy_drop(args.ticket_id, confirmed_drop)

        # 所有 set-* 欄位寫入預設自動提交：未提交的票檔會在後續 merge／restore／
        # 他方裸 commit 時遺失或被混入。where 路徑型輸入的範圍宣告變更以
        # where.files 為 section，使其可獨立於其他操作被稽核。
        commit_failed = git_utils.commit_ticket_md_reporting(
            f"set-{actual_field_name}", str(ticket_path), args.ticket_id,
            "where.files" if synced_files is not None else actual_field_name,
            operation=f"set-{actual_field_name}",
        )

    print(format_info(InfoMessages.FIELD_UPDATED, ticket_id=args.ticket_id, field_name=actual_field_name))
    if synced_files is None:
        print(f"   新值: {new_value}")
        if actual_field_name == "where":
            # 非路徑型輸入不同步 files：整份輸入退回
            # layer 描述，files 完全不變。印出實際寫入的 files 陣列，讓這個
            # 靜默失敗對呼叫者可見（不能只靠上面那行「新值」，那是 layer 的值）。
            current_files = existing.get("files", []) if isinstance(existing, dict) else []
            print(f"   where.files 未變更（非路徑型輸入，僅更新 layer，維持原本 {len(current_files)} 項）:")
            for entry in current_files:
                print(f"      - {entry}")
    else:
        # 路徑型輸入未寫 layer，印「新值」會讓操作者以為整個 where 被替換
        print("   where.layer 未變更（路徑型輸入只同步 files；需改 layer 請用 --layer）")
    if synced_files is not None:
        print(FieldsMessages.WHERE_FILES_SYNCED.format(count=len(synced_files)))
        for entry in synced_files:
            print(f"      - {entry}")
        if hook_touched:
            from ticket_system.commands.create import print_hook_ticket_reminder

            print_hook_ticket_reminder()
        # 目錄級 where.files 宣告 WARNING（PC-BAL-040）
        from ticket_system.lib.field_validators import (
            directory_declaration_warnings,
            missing_where_paths,
        )
        from ticket_system.lib.paths import get_project_root

        for warning in directory_declaration_warnings(synced_files, ticket.get("type")):
            print(warning)
        # where.files 路徑存在性 WARNING：set-where 路徑型輸入同上，僅警告不阻擋。
        for missing in missing_where_paths(get_project_root(), synced_files):
            print(format_warning(CreateMessages.WHERE_PATH_NOT_FOUND_WARNING, path=missing))
        _print_no_write_entry_hint(ticket.get("type"), synced_files)
    if actual_field_name == "how":
        _warn_hook_inventory_format(ticket, new_value)
    if actual_field_name in ("title", "what") or synced_files is not None:
        print_scope_sync_hint(ticket, scope_key, args.ticket_id, prior_scope)
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


# ===========================
# 包裝層 - 向後相容 API
# ===========================
# 這些函式保持原有的 API，並委派給通用函式


def execute_get_who(args: argparse.Namespace, version: str) -> int:
    """讀取 Ticket 的 who 欄位"""
    return execute_get_field(args, version, "who")


def execute_set_who(args: argparse.Namespace, version: str) -> int:
    """設定 Ticket 的 who 欄位（整體覆寫 value 或子欄位 --current）。

    value 位置參數已改為可選（nargs='?'），使 --current 可獨立使用；
    兩者皆未提供時視為呼叫錯誤，避免 value=None 誤寫入 who.current。
    """
    current = _get_str_arg(args, "current")
    if current is not None:
        return _execute_set_dict_subfields(args, version, "who", {"current": current})
    if getattr(args, "value", None) is None:
        print(format_error(ErrorMessages.MISSING_FIELD_VALUE, ticket_id=args.ticket_id, field_name="who"))
        return 1
    return execute_set_field(args, version, "who")


def execute_get_what(args: argparse.Namespace, version: str) -> int:
    """讀取 Ticket 的 what 欄位"""
    return execute_get_field(args, version, "what")


def execute_set_what(args: argparse.Namespace, version: str) -> int:
    """設定 Ticket 的 what 欄位"""
    return execute_set_field(args, version, "what")


def execute_get_title(args: argparse.Namespace, version: str) -> int:
    """讀取 Ticket 的 title 欄位"""
    return execute_get_field(args, version, "title")


def execute_set_title(args: argparse.Namespace, version: str) -> int:
    """設定 Ticket 的 title 欄位（2026-08-18 新增）。

    title 與 what 是兩個獨立欄位，本函式刻意不連帶更新 what——量測 741 張票
    有 124 張（17%）兩者不同，模式為 title 作清單顯示用的短標籤、what 作含
    檔案清單與括號補充的完整敘述。同步兩者會抹平該分工。

    本命令補上的是 title 原本不存在的更新途徑：CLI 無設定命令、set-what 只改
    what、直接編輯 frontmatter 被 guard 阻擋，三者交集使 title 一旦寫錯即無法
    修復（PC-BAL-047）。清單類視圖（dashboard / runqueue）顯示的是 title，故
    過期的 title 會持續誤導接手者對票範圍的判斷。
    """
    return execute_set_field(args, version, "title")


def execute_get_when(args: argparse.Namespace, version: str) -> int:
    """讀取 Ticket 的 when 欄位"""
    return execute_get_field(args, version, "when")


def execute_set_when(args: argparse.Namespace, version: str) -> int:
    """設定 Ticket 的 when 欄位"""
    return execute_set_field(args, version, "when")


def execute_get_where(args: argparse.Namespace, version: str) -> int:
    """讀取 Ticket 的 where 欄位"""
    return execute_get_field(args, version, "where")


# 位置參數項目以副檔名結尾（容許 ::read／::write 後綴）即視為帶路徑特徵
_TRAILING_EXTENSION_RE = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,7}(::(read|write))?$")


def _has_path_trait(value: str) -> bool:
    """任一逗號分隔項目含斜線或以副檔名結尾。"""
    return any(
        "/" in item or _TRAILING_EXTENSION_RE.search(item)
        for item in expand_list_arg(value)
    )


def _check_where_input(
    ticket_id: str,
    value: Optional[str],
    layer: Optional[str],
    files_raw: Any,
    version_arg: Optional[str] = None,
) -> Optional[ErrorEnvelope]:
    """set-where 的輸入判定；回傳拒絕原因，可寫入時回傳 None。--layer 的值不檢查。"""
    def reject(errno: str, hint: str) -> ErrorEnvelope:
        return ErrorEnvelope(
            component="set-where", action="validate_where", errno=errno, hint=hint
        )

    piped = [raw for raw in (value, files_raw) if pipe_separated_items(raw)]
    if piped:
        chunks = [c for raw in piped for c in ([raw] if isinstance(raw, str) else raw)]
        command = f"ticket track set-where {ticket_id} --files"
        trailing = f' --layer "{layer}"' if layer is not None else ""
        if version_arg is not None:
            trailing += f" --version {version_arg}"
        return reject(
            "WHERE_PIPE_SEPARATOR", pipe_separator_hint(chunks, command, trailing)
        )
    if value is None:
        return None
    if _parse_where_path_entries(value) is None:
        if _has_path_trait(value):
            return reject(
                "WHERE_VALUE_AMBIGUOUS",
                f"無法判定為路徑清單：{value}。路徑請改用 --files \"<以逗號分隔的清單>\"；"
                "要設定架構層級請用 --layer \"<層級>\"",
            )
    elif files_raw is not None and layer is None:
        return reject(
            "WHERE_VALUE_CONFLICT",
            f"位置參數是路徑清單，又另外給了 --files：{value}。路徑請合併寫進 --files；"
            "要設定架構層級請用 --layer \"<層級>\"",
        )
    return None


def execute_set_where(args: argparse.Namespace, version: str) -> int:
    """設定 Ticket 的 where 欄位（整體覆寫 value 或子欄位 --layer/--files）。

    value 位置參數已改為可選（nargs='?'），使 --layer/--files 可獨立使用；
    三者皆未提供時視為呼叫錯誤，避免 value=None 誤寫入 where.layer。
    子欄位路徑不套用 value 專屬的路徑型輸入同步 where.files 啟發式（該啟發式
    僅服務位置參數場景的語意判定，--files 已是明確輸入，不需要再推斷）。

    2026-09-02 修復：value 與 --layer 同時提供、且未另帶 --files 時，
    先前 value（路徑清單）會被 _execute_set_dict_subfields 的通用子欄位覆寫
    邏輯吃掉——先寫入 layer 子欄位再被 --layer 覆寫，files 完全未同步，且
    CLI 無任何提示。此處補上：value 為路徑型輸入時同步寫入 where.files（與
    純 value、或 value + --files 情境的同步行為一致），--files 顯式提供時
    仍優先於 value 推斷（不變）。
    """
    layer = _get_str_arg(args, "layer")
    files_arg = getattr(args, "files", None)
    files_raw = files_arg if isinstance(files_arg, (str, list)) else None
    rejection = _check_where_input(
        args.ticket_id,
        _get_str_arg(args, "value"),
        layer,
        files_raw,
        _get_str_arg(args, "version"),
    )
    if rejection is not None:
        print(format_error(rejection))
        return 1
    if layer is None and files_raw is None:
        if getattr(args, "value", None) is None:
            print(format_error(ErrorMessages.MISSING_FIELD_VALUE, ticket_id=args.ticket_id, field_name="where"))
            return 1
        return execute_set_field(args, version, "where")

    subfields: Dict[str, Any] = {}
    if layer is not None:
        subfields["layer"] = layer
    if files_raw is not None:
        subfields["files"] = expand_list_arg(files_raw)
    elif getattr(args, "value", None) is not None:
        path_entries = _parse_where_path_entries(args.value)
        if path_entries is not None:
            subfields["files"] = path_entries
    return _execute_set_dict_subfields(args, version, "where", subfields)


def execute_get_why(args: argparse.Namespace, version: str) -> int:
    """讀取 Ticket 的 why 欄位"""
    return execute_get_field(args, version, "why")


def execute_set_why(args: argparse.Namespace, version: str) -> int:
    """設定 Ticket 的 why 欄位"""
    return execute_set_field(args, version, "why")


def execute_get_how(args: argparse.Namespace, version: str) -> int:
    """讀取 Ticket 的 how 欄位"""
    return execute_get_field(args, version, "how")


def execute_set_how(args: argparse.Namespace, version: str) -> int:
    """設定 Ticket 的 how 欄位（整體覆寫 value 或子欄位 --task-type/--strategy）。

    value 位置參數已改為可選（nargs='?'），使 --task-type/--strategy 可獨立使用；
    三者皆未提供時視為呼叫錯誤，避免 value=None 誤寫入 how.strategy。
    """
    task_type = _get_str_arg(args, "task_type")
    strategy = _get_str_arg(args, "strategy")
    if task_type is None and strategy is None:
        if getattr(args, "value", None) is None:
            print(format_error(ErrorMessages.MISSING_FIELD_VALUE, ticket_id=args.ticket_id, field_name="how"))
            return 1
        return execute_set_field(args, version, "how")

    subfields: Dict[str, Any] = {}
    if task_type is not None:
        subfields["task_type"] = task_type
    if strategy is not None:
        subfields["strategy"] = strategy
    return _execute_set_dict_subfields(args, version, "how", subfields)


def execute_set_priority(args: argparse.Namespace, version: str) -> int:
    """設定 Ticket 的 priority 欄位"""
    return execute_set_field(args, version, "priority")


def execute_set_scope_blocker(args: argparse.Namespace, version: str) -> int:
    """事後設定或清除 Ticket 的 scope_blocker 欄位。

    scope_blocker 原僅在建立當下可寫入；凍結前已存在的必要票沒有建立
    時機補這個欄位。本命令補上事後設定路徑，使發版檢查的分組邏輯（依
    scope_blocker 區分阻擋與前移）能把既有必要票歸入阻擋組而非前移清單。

    --reason 與 --clear 互斥（argparse mutually exclusive group 強制）；
    空字串理由視同未給——不寫入空字串，避免下游「scope_blocker and ...」
    的判斷因空字串為 falsy 而靜默落入前移分支，造成「CLI 回報寫入成功但
    發版側視同未設定」的落差。
    """
    reason = getattr(args, "reason", None)
    clear = bool(getattr(args, "clear", False))

    if not clear and not (isinstance(reason, str) and reason.strip()):
        print(format_error(ErrorMessages.MISSING_FIELD_VALUE, ticket_id=args.ticket_id, field_name="scope_blocker"))
        return 1

    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        ticket, error = load_and_validate_ticket(version, args.ticket_id)
        if error:
            return 1

        if clear:
            ticket["scope_blocker"] = None
        else:
            ticket["scope_blocker"] = reason.strip()

        ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
        ticket_loader.save_ticket(ticket, ticket_path)

        commit_failed = git_utils.commit_ticket_md_reporting(
            "set-scope-blocker", str(ticket_path), args.ticket_id, "scope_blocker",
            operation="set-scope-blocker",
        )

    print(format_info(InfoMessages.FIELD_UPDATED, ticket_id=args.ticket_id, field_name="scope_blocker"))
    if clear:
        print("   scope_blocker 已清除")
    else:
        print(f"   scope_blocker: {ticket['scope_blocker']}")
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def execute_add_acceptance(args: argparse.Namespace, version: str) -> int:
    """追加驗收條件到 Ticket。

    與 set-acceptance 對齊三維度（原實作遺漏，實作於 fields.py 簡單欄位
    操作群，044 引入 require_in_progress 時未回頭涵蓋）：
    - identity guard：--as 申報對照 who.current（warn-only，未強制）
    - status guard：allow_pending=True（建票期例行修訂），completed/blocked/
      closed 需 --force
    - auto-commit：寫入後同 set-acceptance 保護等級
    """
    import sys as _sys
    from ticket_system.lib.identity_guard import check_identity
    deny = check_identity(
        version,
        args.ticket_id,
        getattr(args, "as_agent", None),
        command="add-acceptance",
    )
    if deny is not None:
        return deny

    # file_lock 包圍 load → modify → save
    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        ticket, error = load_and_validate_ticket(version, args.ticket_id)
        if error:
            return 1

        force = bool(getattr(args, "force", False))
        ok, error_msg = require_in_progress(
            ticket,
            args.ticket_id,
            "add-acceptance",
            allow_completed=False,
            allow_pending=True,
            force=force,
        )
        if not ok:
            _sys.stderr.write(error_msg + "\n")
            return 2

        acceptance = ticket.get("acceptance") or []
        # value 語意是「條目文字」，正規前綴由這裡補上；呼叫者若自帶
        # [ ]/[x] 開頭（如複製票面既有字面）會先被剝除一次再補正規前綴，
        # 避免雙前綴。剝除函式與 set-acceptance --add/--edit 共用同一份。
        new_item = f"[ ] {_strip_checkbox_prefix(args.value)}"
        acceptance.append(new_item)
        ticket["acceptance"] = acceptance

        ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
        ticket_loader.save_ticket(ticket, ticket_path)

        # 與 set-acceptance 同保護等級的 auto-commit（path-limited）。
        commit_failed = git_utils.commit_ticket_md_reporting(
            "add-acceptance", str(ticket_path), args.ticket_id, "Acceptance Criteria",
            operation="add-acceptance",
        )

    print(format_info(InfoMessages.FIELD_UPDATED, ticket_id=args.ticket_id, field_name="acceptance"))
    print(f"   新增: {new_item}")
    print(f"   目前共 {len(acceptance)} 項")
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def execute_remove_acceptance(args: argparse.Namespace, version: str) -> int:
    """移除驗收條件（按 index，從 1 開始）"""
    import sys

    # file_lock 包圍 load → modify → save
    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        ticket, error = load_and_validate_ticket(version, args.ticket_id)
        if error:
            return 1

        acceptance = ticket.get("acceptance") or []
        index = args.index - 1

        if index < 0 or index >= len(acceptance):
            print(format_error(f"索引超出範圍：{args.index}（共 {len(acceptance)} 項）"), file=sys.stderr)
            return 1

        removed = acceptance.pop(index)
        ticket["acceptance"] = acceptance

        ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
        ticket_loader.save_ticket(ticket, ticket_path)
        commit_failed = git_utils.commit_ticket_md_reporting(
            "remove-acceptance", str(ticket_path), args.ticket_id, "Acceptance Criteria",
            operation="remove-acceptance",
        )

    print(format_info(InfoMessages.FIELD_UPDATED, ticket_id=args.ticket_id, field_name="acceptance"))
    print(f"   移除: {removed}")
    print(f"   剩餘 {len(acceptance)} 項")
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def _set_reverse_source_if_unset(
    target_ticket_id: str, parent_ticket_id: str
) -> Optional[str]:
    """target_ticket 的 source_ticket 為空時寫入 parent_ticket_id（remove 的對稱操作）。

    Best-effort：target 不存在、版本無法解析、已有 source_ticket（無論是否為
    parent）一律不改，已有不同值時由呼叫端的 `check_reverse_source_conflict`
    發 WARNING。只寫檔不 commit，commit 由呼叫端合併為單一提交。

    Returns:
        已寫入時回傳 target ticket 檔路徑；否則 None。
    """
    import sys

    from ticket_system.lib.ticket_validator import extract_version_from_ticket_id

    target_version = extract_version_from_ticket_id(target_ticket_id)
    if target_version is None:
        return None

    target_path = Path(get_ticket_path(target_version, target_ticket_id))
    with file_lock(target_path):
        target_ticket = ticket_loader.load_ticket(target_version, target_ticket_id)
        if not target_ticket or target_ticket.get("source_ticket"):
            return None
        target_ticket["source_ticket"] = parent_ticket_id
        actual_path = Path(target_ticket.get("_path", target_path))
        try:
            ticket_loader.save_ticket(target_ticket, actual_path)
        except (IOError, OSError) as exc:
            sys.stderr.write(
                f"[add-spawned] 反向 source_ticket 寫入失敗 {target_ticket_id}: {exc}\n"
            )
            return None
    return str(actual_path)


def execute_add_spawned(args: argparse.Namespace, version: str) -> int:
    """追加 spawned_tickets 項目（支援多 ID，對齊 Unix 慣例）。

    寫入前不驗證 target 血緣（避免鎖序交錯：驗證需讀 target 票，與本票
    的 file_lock 無關但仍是額外 IO）；新增成功後才對每個 added 值做
    best-effort 血緣衝突提示（見 `check_reverse_source_conflict`），僅
    WARNING 不擋寫入——target 已有不同 source_ticket 時仍允許關聯，只是
    提示可能誤植。
    """
    import sys as _sys

    # file_lock 包圍 load → modify → save
    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        ticket, error = load_and_validate_ticket(version, args.ticket_id)
        if error:
            return 1

        # args.value 為 list（nargs='+'），可能含 1 至多個 ID
        values = args.value if isinstance(args.value, list) else [args.value]

        spawned = ticket.get("spawned_tickets") or []
        added: list[str] = []
        skipped: list[str] = []
        for value in values:
            if value in spawned:
                skipped.append(value)
                continue
            spawned.append(value)
            added.append(value)

        ticket["spawned_tickets"] = spawned

        ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
        ticket_loader.save_ticket(ticket, ticket_path)

    # 反向欄位寫入在本票 file_lock 釋放後進行（各目標票獨立上鎖，不巢狀持有，
    # 理由同 execute_remove_spawned）。本票與被寫入的目標票以單一 commit 提交
    # （commit_ticket_mds_reporting）：spawned_tickets 是血緣欄位，寫入後若停在
    # 未 commit 的 working tree，可能被 git checkout/reset/stash 覆蓋回舊版本。
    commit_paths = [str(ticket_path)]
    reverse_written: list[str] = []
    for value in added:
        target_path = _set_reverse_source_if_unset(value, args.ticket_id)
        if target_path:
            reverse_written.append(value)
            commit_paths.append(target_path)
    commit_failed = git_utils.commit_ticket_mds_reporting(
        "add-spawned", commit_paths, args.ticket_id, "spawned_tickets",
        operation="add-spawned",
    )

    print(format_info(InfoMessages.FIELD_UPDATED, ticket_id=args.ticket_id, field_name="spawned_tickets"))
    if added:
        print(f"   新增: {', '.join(added)}")
    if reverse_written:
        print(f"   已同步寫入反向欄位 source_ticket: {', '.join(reverse_written)}")
    if skipped:
        print(f"   已存在略過: {', '.join(skipped)}")
    # target 已有不同 source_ticket 時保留原值，只提示
    for value in added:
        warning = check_reverse_source_conflict(value, args.ticket_id)
        if warning:
            print(format_warning(warning), file=_sys.stderr)
    print(f"   目前共 {len(spawned)} 項")
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def _clear_reverse_source_if_matches(
    target_ticket_id: str,
    parent_ticket_id: str,
    commit_failures: Optional[list] = None,
) -> bool:
    """若 target_ticket 的 source_ticket 回指 parent_ticket，清除該反向欄位。

    spawned_tickets 的反向欄位是目標票的 source_ticket（見
    ticket_builder.update_source_spawned_tickets：建立衍生票時寫入雙向
    關聯）。移除 spawned_tickets 條目若不同步清這一側，target 票仍會
    宣稱自己衍生自 parent，tree/deps 視圖出現單向殘留關係——即使觸發本
    機制的污染案例本身只污染了單一方向（誤植的 spawned 條目，target 票
    的 source_ticket 未受影響），一般化的移除操作仍須處理這一側，否則
    日後任何一次移除都會留下同型殘留。

    Best-effort：僅在 target 票存在、其 source_ticket 恰為 parent_ticket_id
    時才清除；target 不存在、版本無法解析、或 source_ticket 指向他處
    （代表該票的血緣與本次移除的 parent 無關）一律視為「無需清除」，不
    中斷主流程——移除 spawned_tickets 條目本身已成功，反向欄位清理是
    輔助一致性動作而非必要前提。

    Args:
        target_ticket_id: 被移除的 spawned ticket ID。
        parent_ticket_id: 本次執行 remove-spawned 的 ticket ID。
        commit_failures: 選用的收集清單；反向欄位的 auto-commit 最終失敗時
            追加 target_ticket_id，供呼叫端決定 exit code。

    Returns:
        bool: True 表示已清除並寫入；False 表示無需清除或寫入失敗。
    """
    from ticket_system.lib.ticket_validator import extract_version_from_ticket_id

    target_version = extract_version_from_ticket_id(target_ticket_id)
    if target_version is None:
        return False

    target_path = Path(get_ticket_path(target_version, target_ticket_id))
    with file_lock(target_path):
        target_ticket = ticket_loader.load_ticket(target_version, target_ticket_id)
        if not target_ticket:
            return False
        if target_ticket.get("source_ticket") != parent_ticket_id:
            return False
        target_ticket["source_ticket"] = None
        actual_path = Path(target_ticket.get("_path", target_path))
        try:
            ticket_loader.save_ticket(target_ticket, actual_path)
        except (IOError, OSError):
            return False

        # 同保護等級 auto-commit（見 execute_add_spawned 同一段理由）；
        # 回傳值語意仍是「是否已清除」而非「是否已 commit」，提交最終失敗
        # 經 commit_failures 帶回，由呼叫端轉為 exit code。
        if git_utils.commit_ticket_md_reporting(
            "remove-spawned", str(actual_path), target_ticket_id, "source_ticket",
            operation="remove-spawned",
        ) and commit_failures is not None:
            commit_failures.append(target_ticket_id)
    return True


def execute_remove_spawned(args: argparse.Namespace, version: str) -> int:
    """移除 spawned_tickets 條目（介面比照 remove-acceptance；支援多 ID，對齊 add-spawned）。

    以 ID 而非索引移除（spawned_tickets 本身即 ID 清單，索引語意不穩定
    ——add-spawned 允許任意順序追加，索引會隨其他寫入者的追加而漂移）。
    對不存在的 ID 回報而非靜默：add-spawned 與 acceptance 皆有 add/remove
    對稱介面，spawned_tickets 原僅有 add 無 remove，一旦寫錯就沒有合法
    的更正路徑，只能繞過 hook 直改 ticket md。

    移除成功時，同步清除目標票回指本票的 source_ticket 反向欄位（見
    `_clear_reverse_source_if_matches`），保持雙向血緣一致。
    """
    import sys as _sys

    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        ticket, error = load_and_validate_ticket(version, args.ticket_id)
        if error:
            return 1

        # args.value 為 list（nargs='+'），可能含 1 至多個 ID
        values = args.value if isinstance(args.value, list) else [args.value]

        spawned = ticket.get("spawned_tickets") or []
        removed: list[str] = []
        not_found: list[str] = []
        for value in values:
            if value not in spawned:
                not_found.append(value)
                continue
            spawned.remove(value)
            removed.append(value)

        ticket["spawned_tickets"] = spawned

        ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
        ticket_loader.save_ticket(ticket, ticket_path)

        # 與 add-spawned／add-acceptance 同保護等級的 auto-commit（見
        # execute_add_spawned 同一段註解的理由）。
        commit_failed = git_utils.commit_ticket_md_reporting(
            "remove-spawned", str(ticket_path), args.ticket_id, "spawned_tickets",
            operation="remove-spawned",
        )

    # 反向欄位清理發生在本票的 file_lock 釋放後：每個目標票各自獨立上鎖，
    # 不與本票鎖巢狀持有，避免鎖序交錯（目標票路徑與本票路徑不同檔案，
    # 但巢狀持有仍是不必要的鎖範圍擴張）。
    reverse_cleared: list[str] = []
    reverse_commit_failures: list[str] = []
    for target_id in removed:
        if _clear_reverse_source_if_matches(
            target_id, args.ticket_id, reverse_commit_failures
        ):
            reverse_cleared.append(target_id)
    commit_failed = commit_failed or bool(reverse_commit_failures)

    print(format_info(InfoMessages.FIELD_UPDATED, ticket_id=args.ticket_id, field_name="spawned_tickets"))
    if removed:
        print(f"   移除: {', '.join(removed)}")
    if reverse_cleared:
        print(f"   已同步清除反向欄位 source_ticket: {', '.join(reverse_cleared)}")
    if not_found:
        print(format_warning(f"找不到以下條目（未變更）: {', '.join(not_found)}"), file=_sys.stderr)
    print(f"   目前共 {len(spawned)} 項")

    if not removed:
        return 1
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def execute_set_decision_tree(args: argparse.Namespace, version: str) -> int:
    """設定 Ticket 的 decision_tree_path 欄位（3 個子欄位）"""
    # file_lock 包圍 load → modify → save
    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        ticket, error = load_and_validate_ticket(version, args.ticket_id)
        if error:
            return 1

        dt = ticket.get("decision_tree_path") or {}
        if args.entry:
            dt["entry_point"] = args.entry
        if args.decision:
            dt["final_decision"] = args.decision
        if args.rationale:
            dt["rationale"] = args.rationale

        ticket["decision_tree_path"] = dt

        ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
        ticket_loader.save_ticket(ticket, ticket_path)
        commit_failed = git_utils.commit_ticket_md_reporting(
            "set-decision-tree", str(ticket_path), args.ticket_id, "decision_tree_path",
            operation="set-decision-tree",
        )

    print(format_info(InfoMessages.FIELD_UPDATED, ticket_id=args.ticket_id, field_name="decision_tree_path"))
    for key, val in dt.items():
        print(f"   {key}: {val}")
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0
