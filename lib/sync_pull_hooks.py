"""同步後 hook import 驗證與 hook 自動登記（自 sync-claude-pull.py 純搬移）。"""

import copy
import json
import re
import subprocess
import sys
import time
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None

from lib.hook_registry import (
    COMMAND_TEMPLATE,
    merge_dispatch_registry,
)
from lib.project_hook_registry import (
    manifest_commands,
    sync as project_hook_registry_sync,
)
from lib.sync_pull_merge import (
    print_color,
)
from lib.sync_pull_state import (
    SYNC_STATE_FILENAME,
    _load_sync_state,
    _save_sync_state,
)


# sync-pull 完成後的 hook import 煙霧測試（issue #10 斷裂 4）。
# py_compile 只檢查語法不執行 import，無法偵測上游 lib 重構 / 新增 dependency
# 導致的 runtime import 斷裂；本驗證複用 test-hook-imports.sh。
HOOK_IMPORT_TEST_RELPATH = "scripts/test-hook-imports.sh"
HOOK_IMPORT_TEST_TIMEOUT_SECONDS = 300
# post-sync 檢查中「未驗證」的項目名稱；pull 收尾時於 stderr 末段摘要
_UNVERIFIED_CHECKS: list[str] = []
# test-hook-imports.sh 在有 hook 無法判定（依賴環境不可用）時印出的摘要行開頭
HOOK_IMPORT_INCOMPLETE_MARKER = "Hook import check incomplete:"


def verify_hook_imports(project_root: Path) -> int:
    """sync-pull 完成後執行 hook import 煙霧測試（issue #10 斷裂 4）。

    py_compile 只檢查語法不執行 import，consumer sync-pull 後若上游 lib 重構或
    新增 dependency 導致 runtime import 斷裂（ModuleNotFoundError），同步主流程
    全綠卻在 hook 實際觸發時才崩潰。本函式呼叫 scripts/test-hook-imports.sh
    對所有 hook 做 import-level 煙霧測試。

    腳本的失敗清單原本輸出至 stdout；本函式於非零 returncode 時將其轉發到
    stderr，使 sync-pull 的失敗訊號集中於 stderr 並回傳非零 exit code。

    腳本不存在 / 子進程無法執行（OSError / Timeout）時 log warning 並回 0，
    不阻擋同步主流程（同步本體已完成，驗證僅為後置安全網）。

    參數:
        project_root: 專案根目錄路徑

    傳回:
        test-hook-imports.sh 的 exit code（0=全通過或 graceful skip，非零=有失敗）
    """
    _UNVERIFIED_CHECKS.clear()
    script = project_root / ".claude" / HOOK_IMPORT_TEST_RELPATH
    if not script.exists():
        # 結束碼維持 0，但 stderr 明示未驗證，不與通過同形
        sys.stderr.write(  # i18n-exempt
            f"\n[sync-pull] hook import 煙霧測試未驗證：驗證腳本不存在（{script}）。"
            "處置：確認 .claude/scripts/test-hook-imports.sh 已同步後手動執行\n"
        )
        _UNVERIFIED_CHECKS.append("hook import 煙霧測試（驗證腳本不存在）")
        return 0

    print_color("執行 hook import 煙霧測試（issue #10 runtime 驗證）...", "yellow")  # i18n-exempt
    try:
        result = subprocess.run(
            ["bash", str(script)],
            capture_output=True,
            text=True,
            timeout=HOOK_IMPORT_TEST_TIMEOUT_SECONDS,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        reason = (
            f"逾時（{HOOK_IMPORT_TEST_TIMEOUT_SECONDS} 秒）"
            if isinstance(exc, subprocess.TimeoutExpired)
            else f"無法執行（{exc}）"
        )
        # 結束碼維持 0（同步本體已完成），但 stderr 明示未驗證，不與通過同形
        sys.stderr.write(  # i18n-exempt
            f"\n[sync-pull] hook import 煙霧測試未驗證：{reason}。"
            "處置：手動執行 bash .claude/scripts/test-hook-imports.sh\n"
        )
        _UNVERIFIED_CHECKS.append("hook import 煙霧測試（逾時或無法執行）")
        return 0

    if result.returncode == 0:
        if HOOK_IMPORT_INCOMPLETE_MARKER in (result.stdout or ""):
            # 依賴環境建不起來（uv 不存在、離線）的 hook 無法判定：示警但不阻擋，
            # 且不可印「全數通過」，否則與真的通過同形
            sys.stderr.write("\n[sync-pull] hook import 煙霧測試未完整：部分 hook 無法判定\n")  # i18n-exempt
            sys.stderr.write(result.stdout)
            print_color("   hook import 煙霧測試未完整（見上方無法判定清單），未阻擋同步", "yellow")  # i18n-exempt
            _UNVERIFIED_CHECKS.append("hook import 煙霧測試（部分 hook 無法判定）")
            return 0
        print_color("   hook import 煙霧測試全數通過", "green")  # i18n-exempt
        return 0

    # 失敗：將腳本的失敗清單（stdout）與任何 stderr 轉發到 stderr
    sys.stderr.write("\n[sync-pull] hook import 驗證失敗：\n")  # i18n-exempt
    if result.stdout:
        sys.stderr.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)
    sys.stderr.write("\n")
    return result.returncode


def rebuild_local_hooks_from_registry(project_root: Path) -> str:
    """pull 收尾依專案 hook 清冊重建 settings.local.json 的 hooks 區段；回傳報告。

    失敗不改 pull 結束碼，但寫 stderr 並記日誌（品質基線規則 4）。
    """
    import logging

    logger = logging.getLogger("project-hook-registry-sync")
    try:
        report = project_hook_registry_sync(project_root, logger)
    except ImportError as e:
        report = f"[project-hook-registry-sync] 缺 pyyaml，未重建 settings.local.json：{e}"  # i18n-exempt
    except Exception as e:  # 重建失敗不中止 pull；錯誤以 stderr 呈現
        report = f"[project-hook-registry-sync] 重建 settings.local.json 失敗：{e}"  # i18n-exempt
    if report:
        # 用 info 而非 warning：pull 未設定 logging handler，warning 會經 lastResort 再印一次 stderr
        logger.info(report)
        sys.stderr.write(report + "\n")
    return report


def verify_local_settings_no_hooks(project_root: Path) -> None:
    """Post-sync 告警：settings.local.json 不該含 hook 註冊（framework issue #11）。

    註冊分流（與 sync-pull.md〈幽靈註冊處置〉一致）：框架 hook 由上游註冊於
    settings.json；專案自有 hook 寫進專案 hook 清冊（.claude/project-integration/
    hook-registry.yaml），由框架產生 settings.local.json 的註冊，清冊產生的條目
    不告警。其餘 local 註冊：settings.local.json 為 sync 排除檔（local-only），
    框架版本遷移 / relocate 無法觸及，殘留註冊 relocate 後成幽靈
    （ARCH-TUNL-001、PC-148）。本檢查於 sync-pull 完成後告警，
    warn-only 不阻擋同步——同步本體已完成，此為後置安全網，對齊 SessionStart
    find_local_hook_registrations 的偵測，補上「sync 端」的告警時機。

    讀檔 / 解析失敗時靜默跳過（後置安全網不應因 local 檔異常中斷同步收尾）。
    """
    local_path = project_root / ".claude" / "settings.local.json"
    if not local_path.is_file():
        return
    try:
        data = json.loads(local_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, dict) or not hooks:
        return
    # 專案 hook 清冊產生的條目合法，不示警；與 coverage check 用同一判定（lib.project_hook_registry）。
    # 清冊無法判定（無 pyyaml、格式錯誤）時回傳 None，照舊對全部條目示警並註明。
    legitimate = manifest_commands(project_root)
    unlisted_events = sorted({
        event
        for event, groups in hooks.items()
        if isinstance(groups, list)
        for group in groups
        if isinstance(group, dict)
        for hook in group.get("hooks", [])
        if isinstance(hook, dict) and hook.get("command") not in (legitimate or set())
    })
    if not unlisted_events:
        return
    events = ", ".join(unlisted_events)
    undetermined = "（專案 hook 清冊無法判定，全部列入）" if legitimate is None else ""  # i18n-exempt
    sys.stderr.write(
        f"\n[sync-pull] 警告：settings.local.json 含不在專案 hook 清冊的 hook 註冊{undetermined}（事件: {events}）。\n"  # i18n-exempt
    )
    advice = (
        "   框架 hook 應只註冊於 settings.json（PC-148 單一註冊來源）；"  # i18n-exempt
        "settings.local.json 為 sync 排除檔，殘留註冊 relocate 後會成幽靈。"  # i18n-exempt
        "處置：幽靈註冊執行 hook-registration-coverage-check.py --fix 清理；"  # i18n-exempt
        "框架 hook 上游已註冊者刪除 settings.local.json 的重複；"  # i18n-exempt
        "上游未註冊的框架 hook 回報 framework issue；"  # i18n-exempt
        "專案自有 hook 寫進 .claude/project-integration/hook-registry.yaml（見 sync-pull.md〈幽靈註冊處置〉）。"  # i18n-exempt
    )
    print_color(advice, "yellow")


# settings.json 中 hook command 字串萃取「.claude/ 之後腳本相對路徑」的正則。
# 容錯呼叫前綴（uv run --quiet / python3 等 shell 包裝）與 $CLAUDE_PROJECT_DIR
# 變數——這些前綴不影響「是哪支腳本」的身分，只影響「怎麼呼叫」。
_HOOK_CMD_SCRIPT_RE = re.compile(r"\.claude/([^\s'\"]+?\.py)")


def _collect_registered_hook_script_paths(settings_data: dict) -> set[str]:
    """從 settings.json 的 hooks 區塊萃取已註冊腳本的正規化路徑集合。

    去重 key 必須是腳本身分（如 `hooks/foo.py`），不能是完整 command 字串——
    同一腳本在 settings.json 可能同時以裸路徑與 `uv run --quiet` 前綴兩種形式
    存在，字串比對會把兩者判為不同項而重複登記，且登記與檢查用的是同一組
    字串，此類分裂無法自我發現（永遠自洽）。改用剝除呼叫前綴與
    $CLAUDE_PROJECT_DIR 變數後的腳本路徑作 key，才能正確辨識「同一腳本」。

    參數:
        settings_data: 已解析的 settings.json 內容

    傳回:
        set[str]: 正規化後的腳本相對路徑（如 `hooks/foo.py`、
        `skills/bar/hooks/baz.py`），不含呼叫前綴與 $CLAUDE_PROJECT_DIR 變數
    """
    paths: set[str] = set()
    for entries in settings_data.get("hooks", {}).values():
        for entry in entries:
            for hook in entry.get("hooks", []):
                match = _HOOK_CMD_SCRIPT_RE.search(hook.get("command", ""))
                if match:
                    paths.add(match.group(1))
    return paths


# 一筆註冊的身分：(事件, matcher, 腳本路徑)；matcher 缺席與空字串相同
HookRegistration = tuple[str, str, str]


def _registration_of(event: str, entry: dict, command: str) -> HookRegistration | None:
    script = _script_of(command)
    return (event, entry.get("matcher") or "", script) if script else None


def _collect_hook_registrations(settings_data: dict) -> set[HookRegistration]:
    """從 settings.json 形狀的 dict 收集註冊三元組。

    重複執行的判定用此函式：同一腳本掛在不同事件或 matcher 是各自獨立的觸發點。
    只需判斷腳本是否已註冊時用 _collect_registered_hook_script_paths。
    """
    registrations = {
        _registration_of(event, entry, hook.get("command", ""))
        for event, entries in settings_data.get("hooks", {}).items()
        for entry in entries
        for hook in entry.get("hooks", [])
    }
    registrations.discard(None)
    return registrations


def _warn_missing_optional_dependency(  # i18n-exempt
    project_root: Path, func_name: str, module_name: str
) -> None:
    """降級路徑雙通道可觀測性：stderr 即時可見 + 檔案日誌持久化。

    Why：呼叫端因軟性依賴缺失而降級回傳 0 時，該回傳值與「無事可做」的
    正常結果不可區分，呼叫端與使用者皆無訊號可辨別是降級還是正常結果
    （observability-rules 規則 1 / quality-baseline 規則 4）。

    Action：僅補訊號，不改變降級行為本身（缺相依仍應跳過而非中止整個
    pull），故回傳值語意不變，本函式無回傳值。
    """
    message = (
        f"[sync-pull] {func_name} 降級：缺少 {module_name}，"
        f"已跳過 hook 自動登記（回傳 0，與「無 hook 需登記」的正常結果同值）\n"
    )
    sys.stderr.write(message)
    log_dir = project_root / ".claude" / "hook-logs" / "sync-claude-pull"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"sync-claude-pull-{time.strftime('%Y%m%d')}.log"
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] WARNING - {message}")
    except OSError:
        pass  # 日誌檔寫入失敗不可阻斷主流程；stderr 已提供即時訊號


def _warn_auto_register_skipped(rel_path: str, exc: Exception) -> None:  # i18n-exempt
    """auto_register 因讀取/解析失敗略過時，寫 stderr 指出失敗檔與例外摘要。"""
    summary = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
    sys.stderr.write(
        f"[WARNING] auto_register 已略過：{rel_path} 讀取或解析失敗"
        f"（{type(exc).__name__}: {summary}）\n"
    )


def auto_register_hooks(project_root: Path) -> int:  # i18n-exempt
    """Post-sync: reconcile hook-registry.yaml into settings.json."""
    claude_dir = project_root / ".claude"
    registry_path = claude_dir / "config" / "hook-registry.yaml"
    settings_path = claude_dir / "settings.json"
    exclude_path = claude_dir / "hooks" / "hook-exclude-list.json"

    if not registry_path.is_file() or not settings_path.is_file():
        return 0
    if yaml is None:
        _warn_missing_optional_dependency(project_root, "auto_register_hooks", "pyyaml")
        return 0

    try:
        registry_data = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        _warn_auto_register_skipped(".claude/config/hook-registry.yaml", exc)
        return 0
    try:
        settings_data = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _warn_auto_register_skipped(".claude/settings.json", exc)
        return 0

    excluded: set[str] = set()
    if exclude_path.is_file():
        try:
            exc_data = json.loads(exclude_path.read_text(encoding="utf-8"))
            excluded = set(exc_data.get("exclude", []))
        except (OSError, ValueError) as exc:
            # 保守：排除清單不可讀時無法判斷哪些 hook 應排除，本輪不登記任何 hook
            _warn_auto_register_skipped(".claude/hooks/hook-exclude-list.json", exc)
            return 0

    listed_scripts = _listed_registry_scripts(registry_data, claude_dir, excluded)
    dispatch_registrations = _collect_hook_registrations(
        merge_dispatch_registry({}, project_root)
    )
    recorded = _load_auto_registered(claude_dir)

    # 收回在新增之前做：上游改名時舊註冊先移除，新路徑才不會與舊路徑並存。
    reclaimed = _reclaim_auto_registered(
        settings_data, recorded, listed_scripts, dispatch_registrations
    )

    # 已登記 = settings.json 的註冊 + hook-dispatch-registry 的成員。
    # dispatch registry 的 hook 由 hook-dispatcher 以 --group 執行；再以獨立項目寫進
    # settings.json 時兩者 command 字串不同，Claude Code 不去重，每次事件執行兩次。
    # 併入只作判斷用，寫回的仍是未併入的 settings_data。registry 讀取失敗時
    # merge_dispatch_registry 已寫 stderr，此處退回只看 settings.json。
    registered_scripts = _collect_registered_hook_script_paths(
        merge_dispatch_registry(copy.deepcopy(settings_data), project_root)
    )

    added = 0
    added_commands: list[str] = []

    for filename, meta in (registry_data.get("hooks") or {}).items():
        if filename in excluded:
            continue
        if not (claude_dir / "hooks" / filename).is_file():
            continue
        if f"hooks/{filename}" in registered_scripts:
            continue
        # 一律帶 uv run --quiet 前綴（與 dispatch registry 併入時同一模板）：
        # 裸路徑由 OS 依可執行位元與 shebang 執行，可執行位遺失即不執行且無訊號
        cmd = COMMAND_TEMPLATE.format(path=f".claude/hooks/{filename}")
        event = meta.get("event", "")
        matcher = meta.get("matcher", "")
        timeout = meta.get("timeout")
        if not event:
            continue
        _insert_hook_into_settings(settings_data, event, matcher, cmd, timeout)
        added_commands.append(cmd)
        added += 1

    for key, meta in (registry_data.get("skill_hooks") or {}).items():
        parts = key.split("/", 1)
        if len(parts) != 2:
            continue
        skill_name, filename = parts
        if not (claude_dir / "skills" / skill_name / "hooks" / filename).is_file():
            continue
        if f"skills/{skill_name}/hooks/{filename}" in registered_scripts:
            continue
        cmd = COMMAND_TEMPLATE.format(
            path=f".claude/skills/{skill_name}/hooks/{filename}"
        )
        event = meta.get("event", "")
        matcher = meta.get("matcher", "")
        timeout = meta.get("timeout")
        if not event:
            continue
        _insert_hook_into_settings(settings_data, event, matcher, cmd, timeout)
        added_commands.append(cmd)
        added += 1

    if added > 0 or reclaimed:
        settings_path.write_text(
            json.dumps(settings_data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if reclaimed:
        print_color(
            f"   收回 {len(reclaimed)} 筆先前自動登記、清冊已不列或已改由他處註冊的 hook:",  # i18n-exempt
            "yellow",
        )
        for cmd in reclaimed:
            print_color(f"     - {cmd}", "yellow")
    if added > 0:
        print_color(f"   auto-registered {added} hooks into settings.json", "green")  # i18n-exempt
    elif not reclaimed:
        print_color("   all hooks already registered", "green")  # i18n-exempt

    # 紀錄只留仍在 settings.json 的項目：使用者手動刪掉的 command 不再追蹤。
    # 以 command 是否仍存在判定，不扣除 reclaimed：同一 command 掛兩處而只收回
    # 一處時，另一處的紀錄要保留
    present = {
        hook.get("command", "")
        for entries in settings_data.get("hooks", {}).values()
        for entry in entries
        for hook in entry.get("hooks", [])
    }
    final_recorded = (recorded | set(added_commands)) & present
    _save_auto_registered(claude_dir, final_recorded)
    _warn_unrecorded_dispatch_duplicates(
        settings_data, final_recorded, dispatch_registrations
    )

    return added


# .sync-state.json 中記錄 auto_register_hooks 寫進 settings.json 的 command 字串。
# 收回只對這份紀錄內的項目做：沒有紀錄的項目無法證明是本工具產生（可能是上游
# settings.json 原有或使用者手寫），一律不移除。
AUTO_REGISTERED_FIELD = "auto_registered_hook_commands"


def _load_auto_registered(claude_dir: Path) -> set[str]:
    """讀取先前 auto_register 寫入的 command 紀錄；無紀錄或格式不符回空集合。"""
    value = _load_sync_state(claude_dir).get(AUTO_REGISTERED_FIELD)
    if not isinstance(value, list):
        return set()
    return {item for item in value if isinstance(item, str)}


def _save_auto_registered(claude_dir: Path, commands: set[str]) -> None:
    """寫回 command 紀錄，保留 .sync-state.json 其他欄位。

    狀態檔存在但無法解析成 dict 時不寫入：_load_sync_state 對損毀檔回空 dict，
    此時寫回會把損毀檔整個覆寫，原有欄位（基準點等）無從人工救回。
    """
    state_file = claude_dir / SYNC_STATE_FILENAME
    if state_file.exists():
        try:
            parsed = json.loads(state_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            parsed = exc
        if not isinstance(parsed, dict):
            sys.stderr.write(
                f"[sync-pull] {state_file} 無法解析，未寫入 hook 自動登記紀錄"
                "（保留原檔供人工檢查；本次寫入的註冊下次 pull 不會被收回）\n"
            )
            return
    data = _load_sync_state(claude_dir)
    data[AUTO_REGISTERED_FIELD] = sorted(commands)
    _save_sync_state(claude_dir, data)


def _listed_registry_scripts(
    registry_data: dict, claude_dir: Path, excluded: set[str]
) -> set[str]:
    """hook-registry.yaml 目前列出、檔案存在、未被排除的腳本路徑（與新增判準同一組條件）。"""
    scripts: set[str] = set()
    for filename in (registry_data.get("hooks") or {}):
        if filename in excluded:
            continue
        if (claude_dir / "hooks" / filename).is_file():
            scripts.add(f"hooks/{filename}")
    for key in (registry_data.get("skill_hooks") or {}):
        parts = key.split("/", 1)
        if len(parts) != 2:
            continue
        rel = f"skills/{parts[0]}/hooks/{parts[1]}"
        if (claude_dir / rel).is_file():
            scripts.add(rel)
    return scripts


def _script_of(command: str) -> str | None:
    match = _HOOK_CMD_SCRIPT_RE.search(command)
    return match.group(1) if match else None


def _reclaim_auto_registered(
    settings_data: dict,
    recorded: set[str],
    listed_scripts: set[str],
    dispatch_registrations: set[HookRegistration],
) -> list[str]:
    """從 settings_data 移除該收回的紀錄項，回傳被移除的 command（就地修改）。

    該收回：腳本已不在清冊（上游改名或移除），或 dispatch registry 以相同事件與
    matcher 執行同一腳本，或 settings.json 另有不在紀錄內的項目註冊同一腳本
    （上游正式註冊後以上游的事件為準）。
    """
    if not recorded:
        return []
    others: set[str] = set()
    for entries in settings_data.get("hooks", {}).values():
        for entry in entries:
            for hook in entry.get("hooks", []):
                command = hook.get("command", "")
                if command not in recorded:
                    script = _script_of(command)
                    if script:
                        others.add(script)

    def should_reclaim(event: str, entry: dict, command: str) -> bool:
        registration = _registration_of(event, entry, command)
        if registration is None:
            return False
        script = registration[2]
        return (
            script not in listed_scripts
            or registration in dispatch_registrations
            or script in others
        )

    reclaimed: list[str] = []
    hooks_section = settings_data.get("hooks", {})
    for event in list(hooks_section):
        kept_entries = []
        for entry in hooks_section[event]:
            kept_hooks = []
            for hook in entry.get("hooks", []):
                command = hook.get("command", "")
                if command in recorded and should_reclaim(event, entry, command):
                    reclaimed.append(command)
                else:
                    kept_hooks.append(hook)
            if kept_hooks or not entry.get("hooks"):
                entry["hooks"] = kept_hooks
                kept_entries.append(entry)
        if kept_entries:
            hooks_section[event] = kept_entries
        else:
            del hooks_section[event]
    return reclaimed


def _warn_unrecorded_dispatch_duplicates(
    settings_data: dict,
    recorded: set[str],
    dispatch_registrations: set[HookRegistration],
) -> None:
    """沒有紀錄、但與 dispatch registry 註冊三元組相同的 settings.json 項目：只警告不移除。

    典型來源是 dispatch registry 成員在去重修正前被自動登記進 settings.json，
    當時沒有寫入紀錄，無法證明是本工具產生，故列出移除方法交 consumer 自行處理。
    """
    duplicates: list[tuple[str, str, str]] = []
    for event, entries in settings_data.get("hooks", {}).items():
        for entry in entries:
            for hook in entry.get("hooks", []):
                command = hook.get("command", "")
                if command in recorded:
                    continue
                if _registration_of(event, entry, command) in dispatch_registrations:
                    duplicates.append((event, entry.get("matcher", ""), command))
    if not duplicates:
        return
    print_color(
        f"   警告: settings.json 有 {len(duplicates)} 筆 hook 也由 hook-dispatch-registry 執行，"  # i18n-exempt
        "每次事件會執行兩次（未自動移除：沒有自動登記紀錄，無法確認不是手動加入）:",  # i18n-exempt
        "yellow",
    )
    for event, matcher, command in duplicates:
        print_color(
            f"     - .claude/settings.json → hooks.{event}（matcher: {matcher or '（無）'}）: {command}",  # i18n-exempt
            "yellow",
        )
    print_color(
        "   處置：確認不是刻意保留後，從上列區段的 hooks 陣列刪除該筆 command 物件；"  # i18n-exempt
        "該 hook 仍會由 hook-dispatcher 執行。",  # i18n-exempt
        "yellow",
    )


def _insert_hook_into_settings(  # i18n-exempt
    settings_data: dict, event: str, matcher: str, cmd: str, timeout: int | None
) -> None:
    hooks_section = settings_data.setdefault("hooks", {})
    event_entries = hooks_section.setdefault(event, [])

    target = None
    for entry in event_entries:
        if entry.get("matcher", "") == matcher:
            target = entry
            break

    if target is None:
        target = {"hooks": []}
        if matcher:
            target["matcher"] = matcher
        event_entries.append(target)

    hook_entry: dict = {"type": "command", "command": cmd}
    if timeout:
        hook_entry["timeout"] = timeout
    target["hooks"].append(hook_entry)
