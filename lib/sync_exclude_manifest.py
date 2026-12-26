"""Sync 排除分類 SSOT（Single Source of Truth）manifest。

本模組為 .claude/ 同步機制的 local-only / 敏感憑證分類唯一來源，
消除 sync-claude-push.py / sync-claude-status.py 三件套
（EXCLUDE_PATTERNS + EXCLUDE_SUFFIXES + EXCLUDE_NAME_PREFIXES）
與 should_exclude() / compute_content_hash() 在多檔重複定義造成的漂移
（ARCH-020）。

設計原則：
- 對外暴露「原始分類 frozenset」（LOCAL_ONLY_PATTERNS / CREDENTIAL_PATTERNS /
  EXCLUDE_SUFFIXES / EXCLUDE_NAME_PREFIXES），各腳本依需要組合，避免新漂移面。
- 「組合集合」（SYNC_EXCLUDE_ALL）以具名常數呈現並附單行理由，
  讓組合語意顯性化而非散落各腳本各自拼裝。
- should_exclude 與 compute_content_hash 為唯一實作，三腳本與 hook 一律 import。

匯入範本（uv run --script 獨立檔不能直接 import，需 sys.path.insert）：

    # .claude/hooks/ 下的 hook：
    sys.path.insert(0, str(Path(__file__).parent / "lib"))
    from sync_exclude_manifest import should_exclude, compute_content_hash

    # .claude/scripts/ 下的三腳本：
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from sync_exclude_manifest import should_exclude, compute_content_hash

本模組屬框架資產，正常 sync（不在排除清單內）。
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from typing import Iterable

# ============================================================================
# 原始分類 frozenset（對外暴露，各腳本依需要組合）
# ============================================================================
#
# 排除分類（新增項目時請對應下列四類之一，若都不符合請先評估是否應進 framework）
#
# 類型 A - Runtime state（本 session 執行期狀態，專案特定且會隨時間變動）
#   特徵：記錄當前派發/Hook/PM 狀態，跨專案共用會造成狀態污染
#   範例：dispatch-active.json、hook-state/、pm-status.json
#
# 類型 B - Local-only settings（各專案個別設定，不應跨專案同步）
#   特徵：每個專案 preserve/狀態/覆蓋設定獨立管理
#   範例：settings.local.json、.sync-state.json
#
# 類型 C - Session-bound log（本地產生的日誌/交接檔案）
#   特徵：只對本機 session 有意義，無跨專案共用價值
#   範例：hook-logs/、handoff/、PM_INTERVENTION_REQUIRED、ARCHITECTURE_REVIEW_REQUIRED
#
# 類型 E - Per-project tracked layer（git tracked 但不跨專案同步的內容）
#   特徵：在專案 git 中 track，經 should_exclude 於 push 與 pull 雙向排除——
#         push 時不推到框架/skills repo，pull 時亦不被上游覆蓋或當 stale 刪除。
#         per-project 落地層本就不該被任一方向的同步動作觸碰。
#   與類型 A/B/C 差異：A/B/C 不 git track（在 .gitignore 中）；E 要 git track
#   範例：skills/*/references/project-integration/（per-project 落地層）、
#         sync-preserve.yaml、sync-skills.yaml（consumer 的同步宣告）
#
# 新增機制時的 checklist 與決策流程見 .claude/references/sync-exclusion-guide.md

# 要求 .gitignore 涵蓋的工具產物（Python 快取與虛擬環境）。具名拆出是為了讓
# 「全部工具產物」可由本集合與 TOOL_ARTIFACT_PATTERNS 推導（見
# ALL_TOOL_ARTIFACT_PATTERNS），sync-claude-pull 的備份排除即由此推導。
GITIGNORED_TOOL_ARTIFACT_PATTERNS = frozenset({
    "__pycache__",
    ".pytest_cache",
    ".venv",
})

# 本地專有名稱（類型 A/B/C + 工具產物）：sync 時不推送、不覆蓋、不納入 hash
LOCAL_ONLY_PATTERNS = GITIGNORED_TOOL_ARTIFACT_PATTERNS | frozenset({
    # 類型 C - Session-bound log
    "handoff",
    "hook-logs",
    "PM_INTERVENTION_REQUIRED",
    "ARCHITECTURE_REVIEW_REQUIRED",
    "TASK_AVOIDANCE_FIX_MODE",  # PM task-avoidance fix-mode flag（與上述兩 flag 同族 runtime；
                               # 曾僅進 gitignore-check REQUIRED 未進 manifest，雙 SOT 漂移補齊）
    # 類型 A - Runtime state
    "pm-status.json",
    "dispatch-active.json",
    "dispatch-active.lock",    # dispatch tracker advisory lock（.json 已排除，.lock 補齊）
    "scheduled_tasks.lock",    # scheduled tasks runtime lock（session-local）
    ".allocator.lock",         # error-pattern 編號配發互斥鎖（用完不刪，#151）
    ".readme-index.lock",      # error-pattern README 索引重建互斥鎖（用完不刪，#151）
    "hook-state",
    # 工具產物（Python 快取）見 GITIGNORED_TOOL_ARTIFACT_PATTERNS，以聯集併入
    # 類型 B - Local-only settings
    # sync-skills.yaml、sync-preserve.yaml 已改歸類型 E（PER_PROJECT_PATTERNS），見該處
    ".sync-state.json",
    ".sync-conflicts",         # 三方合併衝突暫存目錄（pull/push 皆不同步，本地手動解決）
    "settings.local.json",
    ".zhtw-mcp-skip",          # 各專案 opt-out 繁中檢查的 flag，per-project 決定
    ".skill-sync-base",        # skill-sync 同步基準標記，依設計只留本機（寫在 skills/<name>/ 底下）
})

# 可能出現在巢狀位置的 local-only 名稱：gitignore 條目須用 `.claude/**/<名稱>`，
# `.claude/<名稱>` 只比對 .claude/ 根層，忽略不了巢狀位置（git 對含中間斜線的條目錨定該目錄）。
#
# 範圍是 LOCAL_ONLY_PATTERNS 全部：should_exclude 對它們採路徑任一段同名即排除，
# 等於宣告這些名稱出現在任何深度都是 local-only；.gitignore 的涵蓋範圍須與之一致，
# 否則檢查判定已涵蓋、git 卻沒忽略（實測 .claude/hooks/hook-logs/、
# .claude/skills/doc-flow/hook-logs/、各 skill 的 .venv/、.pytest_cache/）。
# `.claude/**/<名稱>` 也比對根層（** 可為零層），根層的既有用途不受影響。
# LOCAL_ONLY_ROOT_DIRS 的通用名（logs、state、worktrees）只在根層是 local-only，不在此集合。
NESTED_LOCAL_ONLY_NAMES = LOCAL_ONLY_PATTERNS

# NESTED_LOCAL_ONLY_NAMES 中屬目錄的名稱：尾斜線形式（`hook-logs/`）同樣涵蓋各層同名目錄。
NESTED_LOCAL_ONLY_DIR_NAMES = frozenset({
    "handoff",
    "hook-logs",
    "hook-state",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    ".sync-conflicts",
})


def required_gitignore_entry(name: str) -> str:
    """回傳 local-only 名稱對應的必要 .gitignore 條目（巢狀名稱為 `.claude/**/<名稱>`）。"""
    if name in NESTED_LOCAL_ONLY_NAMES:
        return f".claude/**/{name}"
    return f".claude/{name}"


def is_nested_name_covered(name: str, gitignore_lines: Iterable[str]) -> bool:
    """判定 .gitignore 行集合是否涵蓋巢狀名稱（含 skills/<x>/ 底下的標記）。

    判定依據為 git check-ignore 實測真值表：裸名、`**/<名稱>`、`/**/<名稱>`、
    `.claude/**/<名稱>`、`/.claude/**/<名稱>` 涵蓋；`/<名稱>`、`.claude/<名稱>`、
    `.claude/skills/*/<名稱>`、尾斜線形式不涵蓋（目錄名稱如 __pycache__ 例外：
    尾斜線形式 `<名稱>/`、`**/<名稱>/`、`.claude/**/<名稱>/` 涵蓋）。不處理否定行的順序語意。
    """
    covering = {
        name,
        f"**/{name}",
        f"/**/{name}",
        f".claude/**/{name}",
        f"/.claude/**/{name}",
    }
    if name in NESTED_LOCAL_ONLY_DIR_NAMES:
        covering |= {f"{n}/" for n in tuple(covering)}
    if name.endswith(".lock"):
        # 副檔名萬用字元同樣不帶中間斜線或以 ** 起頭，涵蓋各層
        covering |= {"*.lock", "**/*.lock", "/**/*.lock", ".claude/**/*.lock", "/.claude/**/*.lock"}
    return any(line.strip() in covering for line in gitignore_lines)

# 僅 .claude/ 根層的 local-only 目錄。
#
# 與 LOCAL_ONLY_PATTERNS 的差異：這些名稱（logs / state）過於通用，作為 part-level
# 黑名單會誤殺 skill 內部的同名 live 目錄（例：
# skills/cc-release-impact-review/state/last-reviewed.md 是 skill 維護的去重狀態
# 真實 tracked 檔，非 runtime 污染）。故僅在「相對 claude_dir 路徑的第一段」命中時
# 排除，避免 false positive 阻斷 live 內容同步或被 --clean 誤刪。
#
# 對應 .gitignore 以 root-anchored 形式宣告（.claude/logs/ 與 .claude/state/）。
LOCAL_ONLY_ROOT_DIRS = frozenset({
    "logs",     # 類型 C - session log 根目錄（曾外洩遠端，補入防再洩）
    "state",    # 類型 A - session state markers 根目錄（runtime，曾外洩遠端）
    # 類型 A - agent worktree 根目錄（runtime，本地 agent worktree 產物；曾誤推遠端為
    # 6 個 gitlink 160000 垃圾）。採 root-anchored 而非 part-level：worktrees 雖為
    # 具名（無已知 skill 內部同名巢狀目錄，目前 part-level 不會誤殺），但語意上
    # .claude/worktrees/ 必為根層 runtime 產物，root-anchored 對未來新增的巢狀
    # worktrees/ 目錄天然免疫（與 logs / state 同策略）。對應 .gitignore 既有
    # root-anchored 宣告 .claude/worktrees/。
    "worktrees",
})

# 類型 E 的根層錨定版本：不跨專案同步、但專案 repo 可正常 git track 的根層目錄。
# 與 LOCAL_ONLY_ROOT_DIRS 同為 root-anchored（skills/*/plans/ 等巢狀同名目錄不受影響），
# 差別在不進 GITIGNORE_EXPECTED：防外洩由 should_exclude 完成（push 複製到遠端前、
# clean-check 判定 untracked 前皆以它過濾），.gitignore 不是防線；列入 .gitignore
# 必要清單只會讓 consumer 的計畫、分析與 ticket 備份無法入版控。
#
# 專案產物（非框架資產）：以下三者為 per-project 工作產物，框架定義目錄結構但
# 目錄內的實例屬各專案私有，跨專案 sync 會把他專案的 ticket 備份 / 分析 / 計畫
# 推進公開框架 repo 造成污染。
#
# [維護者警告 — 勿於 sync-pull 衝突時還原] 此三條曾於框架 repo 累積大量孤兒
# （某下游專案 78 個 migration-backups + 6 analyses + 5 plans 被誤推進公開 repo）。
# 本條目即為根除該污染的防護。曾因另一專案 full-overlay sync-push 攜帶舊版 manifest
# 而被靜默蓋掉，pull 三方合併再把刪除帶回下游，形成 clobber 循環。若你在 sync
# 衝突中看到「刪除這三行」的 delta，那是上游被舊 manifest 覆蓋的結果，非有意移除，
# 請採 local（保留本三條），勿還原。根治需框架維護者在 canonical 源頭一併保留本條目。
PER_PROJECT_ROOT_DIRS = frozenset({
    "migration-backups",  # ticket migrate 自動產生的 ticket md 備份
    "analyses",           # 專案分析報告產物
    "plans",              # 專案計畫 / 設計 / 遷移文件
})

# 類型 F - 發佈通道資產（只作用於 pull，push 不排除）
# 發佈通道資產，不屬框架資產：.github/ 隨發版推送到 canonical 根目錄（issue 範本），
# 但 consumer 的 .claude/ 下不該出現；故僅 pull 方向排除，root-anchored。
PULL_ONLY_EXCLUDE_ROOT_DIRS = frozenset({".github"})

# 類型 D - 敏感憑證（嚴禁推送至公開 repo；含密鑰/token/環境變數，外流即安全事故）
CREDENTIAL_PATTERNS = frozenset({
    ".env",
    ".env.local",
    ".env.production",
    "credentials.json",
    "secrets.yaml",
    "secrets.json",
    ".secrets",
    # 目錄層級排除（與 .secrets 對齊）
    "secrets",
    "private",
    ".keys",
    # 無副檔名 SSH 私鑰慣例名稱：EXCLUDE_SUFFIXES（副檔名）與 EXCLUDE_NAME_PREFIXES
    # （.env./secret 前綴）兩維度皆不涵蓋此類檔名，須以精確名稱補列（IMP-BAL-006）。
    # 對應公鑰（*.pub）刻意不排除：公鑰非敏感資料（非對稱加密設計下無法反推私鑰或
    # 用於簽署/解密），排除與否不影響安全性，保留同步以維持團隊協作可用性。
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
})

# 類型 E - Per-project tracked layer（git tracked 但不跨專案同步）
# 經 should_exclude 於 push 與 pull 雙向生效——pull 端的三方合併
# （apply_upstream_delta）與 full overlay（cleanup_stale_files / sync_directory）
# 皆呼叫 should_exclude，故本集合亦在 pull 側跳過同步，不會覆蓋或誤刪本地既有
# 內容。這些名稱不加入 .gitignore（專案要 git track）。
# 與 LOCAL_ONLY_PATTERNS 差異：LOCAL_ONLY 同時要求 .gitignore 涵蓋；本集合不要求。
PER_PROJECT_PATTERNS = frozenset({
    "project-integration",  # 各 skill 的專案落地層（per-project 案例/Hook 對齊/CLI 接線）
    # version-release CLI 專案配置（release workflow / tag 格式 / worklog 路徑
    # 皆 per-project，跨專案 sync 會以他專案設定覆蓋本專案；本專案 repo 內正常 track）
    ".version-release.yaml",
    # consumer 的同步宣告：人寫的設定，要跟著 commit 走。gitignore 會讓它只存在建立它的
    # checkout，新 clone 或 linked worktree 讀不到，preserve 保護與 private 排除因此失效。
    "sync-skills.yaml",    # 選擇性 skill 同步設定（mode/include/private）
    "sync-preserve.yaml",  # pull 不覆蓋、push 不推送的本地特化檔清單
    # 同步基準點與版本 pin（lib/sync_base_store.py）：描述已提交內容對應的上游版本，
    # 要跟著 commit 走；新 clone 讀得到 base 才能三方合併。
    "sync-base.json",
})

# 前版要求 .gitignore 涵蓋、現已改歸類型 E 的名稱。consumer 的 .gitignore 若仍忽略它們，
# 宣告檔就進不了版控；SessionStart gitignore 檢查與 project-init onboard 據此提示可移除。
RETIRED_GITIGNORE_NAMES = frozenset({"sync-skills.yaml", "sync-preserve.yaml"})

# 工具產物（不要求 .gitignore 涵蓋）：linter／typechecker 快取與覆蓋率報告。
# push 以 git archive 只取 tracked 樹，這些產物本就推不出去；排除它們是讓
# push clean-check 不把未追蹤的快取判為 dirty 而 abort、content hash 不把
# 本機快取算進指紋、pull 不把本機快取當孤兒清理。
# 刻意不進 GITIGNORE_EXPECTED：進了就會讓每個 consumer 的 SessionStart
# gitignore 檢查多出缺項提示，而這些產物漏寫 .gitignore 也不會外洩。
# 與 skill-sync cli.py TOOL_ARTIFACT_DIRS 的對應：
#   - `build` 不列：本集合以路徑段比對、作用域是整個 .claude/，`build` 是通用
#     目錄名，會誤排除 skill 內同名的正常目錄；skill-sync 作用域只到單一 skill
#     目錄，誤傷面較小。
#   - `<套件>.egg-info/` 以路徑段後綴比對（TOOL_ARTIFACT_DIR_SUFFIXES），不列在本集合。
#   - `.venv`／`__pycache__`／`.pytest_cache` 在 LOCAL_ONLY_PATTERNS（已要求
#     .gitignore 涵蓋，維持不動）；`hook-logs` 在 LOCAL_ONLY_PATTERNS 類型 C。
TOOL_ARTIFACT_PATTERNS = frozenset({
    ".ruff_cache",
    ".mypy_cache",
    "htmlcov",
})

# 以路徑段後綴比對的工具產物目錄（pip／uv build 產生的 <套件>.egg-info/）。
TOOL_ARTIFACT_DIR_SUFFIXES = frozenset({".egg-info"})

# 全部以名稱比對的工具產物（不論是否要求 .gitignore 涵蓋）。供只該排除工具產物、
# 不該排除本地狀態的消費端推導，例如 sync-claude-pull 的備份：備份是給使用者
# 手動還原用的，排除 LOCAL_ONLY 全集會讓還原時遺失 settings.local.json 等本地狀態。
ALL_TOOL_ARTIFACT_PATTERNS = GITIGNORED_TOOL_ARTIFACT_PATTERNS | TOOL_ARTIFACT_PATTERNS

# 副檔名排除（含憑證副檔名 .pem/.key/.p12/.pfx/.jks，類型 D 最高風險維度）
EXCLUDE_SUFFIXES = frozenset({".pyc", ".pem", ".key", ".p12", ".pfx", ".jks"})

# 檔案名稱前綴匹配（涵蓋 .env.staging, secrets_prod.json 等變體）
EXCLUDE_NAME_PREFIXES = frozenset({
    ".env.",    # .env.staging, .env.test, .env.development 等
    "secret",   # secrets.json, secret_key.txt 等
})

# ============================================================================
# 組合集合（具名常數 + 單行理由，組合語意顯性化）
# ============================================================================

# content hash 與 copy 共用的完整名稱黑名單：local-only + 敏感憑證 +
# per-project tracked layer + 工具產物皆須排除。經 should_exclude 消費後於 push
# （sync-claude-push.py / sync-claude-status.py）與 pull（sync-claude-pull.py
# 的三方合併與 full overlay）雙向生效。四個成員集合各自的方向語意是否隨此
# 組合保留，已個別於各自定義處註明（LOCAL_ONLY_PATTERNS/CREDENTIAL_PATTERNS
# 本就雙向排除；PER_PROJECT_PATTERNS、TOOL_ARTIFACT_PATTERNS 見上方註解，同樣雙向）。
SYNC_EXCLUDE_ALL = (
    LOCAL_ONLY_PATTERNS | CREDENTIAL_PATTERNS | PER_PROJECT_PATTERNS | TOOL_ARTIFACT_PATTERNS
)

# .gitignore 必須涵蓋的 local-only 名稱（gitignore↔manifest 交叉驗證基準）。
#
# 與 LOCAL_ONLY_PATTERNS 同義：這些是各專案個別管理、不應被 git track 的 runtime
# state / local-only settings / session log / 工具產物。若 .gitignore 漏列其一，
# push 端 clean-check 會把未追蹤的本地檔判為 dirty 而 abort。
# 故 session-start hook 以此集合交叉驗證 .gitignore 涵蓋度，偵測未來漂移。
#
# 不含 CREDENTIAL_PATTERNS：憑證的 gitignore 涵蓋由 .env / secret 等專用 glob
# 規則處理（且部分為目錄層級），語意與 local-only 名稱比對不同，故分開不混入。
# 含 LOCAL_ONLY_ROOT_DIRS：logs / state 同須在 .gitignore 宣告（root-anchored 形式），
# 故併入交叉驗證基準。
#
# 不含類型 E（PER_PROJECT_PATTERNS、PER_PROJECT_ROOT_DIRS）：它們不同步但專案 repo 可
# 正常 track，列入會要求 consumer 忽略自己的計畫、分析與發版設定。
GITIGNORE_EXPECTED = LOCAL_ONLY_PATTERNS | LOCAL_ONLY_ROOT_DIRS

# 不屬 sync manifest、但同樣必須寫進 .gitignore 的本機產物：專案根層的測試覆蓋率報告、
# Claude Code 寫在 .claude/ 下的工具輸出暫存，以及專案根的排查檔目錄 scratch/。
# 三者不在 should_exclude 範圍內，只要求 .gitignore 宣告，故與 GITIGNORE_EXPECTED 分開列。
GITIGNORE_EXTRA_ENTRIES = frozenset({"coverage/", ".claude/tool-results/", "/scratch/"})


def required_gitignore_entries() -> frozenset[str]:
    """回傳 .gitignore 必要條目的完整集合。

    SessionStart 的 gitignore 檢查與 project-init onboard 都從這裡取清單，
    兩邊不各自維護副本；清單不同時，照 onboard 補完 .gitignore 的專案仍會
    在首次 git add .claude 時夾帶 local-only 檔案。
    """
    manifest_entries = {required_gitignore_entry(name) for name in GITIGNORE_EXPECTED}
    return frozenset(manifest_entries) | GITIGNORE_EXTRA_ENTRIES


def retired_gitignore_lines(lines: Iterable[str]) -> list[str]:
    """回傳 .gitignore 中仍在忽略 RETIRED_GITIGNORE_NAMES 的原始行（原樣、依出現順序）。

    比對去掉前導 `/`、`.claude/`、`**/` 後的末段名稱，故 `.claude/**/sync-preserve.yaml`、
    `.claude/sync-preserve.yaml`、`sync-preserve.yaml` 都算。註解、空行與 `!` 反向規則不算。
    """
    found = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith(("#", "!")):
            continue
        token = line.lstrip("/")
        for prefix in (".claude/", "**/"):
            if token.startswith(prefix):
                token = token[len(prefix):]
        if token in RETIRED_GITIGNORE_NAMES:
            found.append(line)
    return found


def gitignore_probe_paths(entry: str) -> tuple[str, ...]:
    """回傳以 git check-ignore 判定條目是否涵蓋時要探測的代表路徑。

    巢狀條目（`.claude/**/<名稱>`）探測根層、一層、二層三個深度，全部被忽略才算涵蓋；
    目錄名稱在路徑後加 `/_probe`，因為不存在的路徑會被 git 當成檔案，
    尾斜線形式的目錄規則比對不到。
    """
    if entry.startswith(".claude/**/"):
        name = entry[len(".claude/**/"):]
        bases = (f".claude/{name}", f".claude/_a/{name}", f".claude/_a/_b/{name}")
        is_dir = name in NESTED_LOCAL_ONLY_DIR_NAMES
    else:
        # 前後斜線都去掉：保留開頭斜線會探測到 repo 外的絕對路徑
        stripped = entry.strip("/")
        name = stripped.split("/")[-1]
        bases = (stripped,)
        is_dir = entry.endswith("/") or name in LOCAL_ONLY_ROOT_DIRS
    if is_dir:
        return tuple(f"{base}/_probe" for base in bases)
    return bases

# 預計算小寫版本，避免每次呼叫 should_exclude 重複計算
_SYNC_EXCLUDE_ALL_LOWER = frozenset(p.lower() for p in SYNC_EXCLUDE_ALL)
# should_exclude 規則 5 的根層錨定集合：local-only（須 gitignore）與 per-project（可 track）
# 兩者在 sync 上同樣排除。
_SYNC_EXCLUDE_ROOT_DIRS_LOWER = frozenset(
    p.lower() for p in LOCAL_ONLY_ROOT_DIRS | PER_PROJECT_ROOT_DIRS
)
_EXCLUDE_SUFFIXES_LOWER = frozenset(s.lower() for s in EXCLUDE_SUFFIXES)
_EXCLUDE_NAME_PREFIXES_LOWER = frozenset(p.lower() for p in EXCLUDE_NAME_PREFIXES)


# ============================================================================
# 唯一實作（should_exclude / compute_content_hash）
# ============================================================================

SYNC_SKILLS_FILENAME = "sync-skills.yaml"


def load_sync_skills_config(claude_dir: Path) -> dict:
    """讀取 .claude/sync-skills.yaml 並回傳結構化設定。

    無檔案時回傳 mode=all 預設值（向後相容：未定義時同步全部 skills）。
    檔案存在但解析失敗時 fail-loud（stderr + raise），不靜默回預設——
    靜默回 all 會繞過使用者刻意設定的 select/none 限制。

    回傳:
        {"mode": "all"|"select"|"none",
         "include": list[str],
         "private": list[str]}
    """
    default = {"mode": "all", "include": [], "private": []}
    config_file = claude_dir / SYNC_SKILLS_FILENAME
    if not config_file.exists():
        return default

    content = config_file.read_text(encoding="utf-8")

    # 簡易行掃描解析（push/pull 環境無 PyYAML 依賴）
    mode = "all"
    include: list[str] = []
    private: list[str] = []
    current_key: str | None = None

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("mode:"):
            val = stripped.split(":", 1)[1].strip()
            if val in ("all", "select", "none"):
                mode = val
            else:
                sys.stderr.write(
                    f"[sync] sync-skills.yaml mode 值無效: {val!r}，"
                    f"合法值為 all/select/none\n"
                )
                raise ValueError(f"sync-skills.yaml mode 無效: {val!r}")
            current_key = None
            continue
        if stripped == "include:":
            current_key = "include"
            continue
        if stripped == "private:":
            current_key = "private"
            continue
        if current_key and stripped.startswith("- "):
            item = stripped[2:].strip()
            if item:
                if current_key == "include":
                    include.append(item)
                elif current_key == "private":
                    private.append(item)
        elif stripped and not stripped.startswith("#"):
            current_key = None

    return {"mode": mode, "include": include, "private": private}


def should_exclude_skill(skill_name: str, config: dict, direction: str) -> bool:
    """判斷特定 skill 是否應排除於 sync（push 或 pull）。

    參數:
        skill_name: skill 目錄名（如 "wrap-decision"）
        config: load_sync_skills_config 回傳值
        direction: "push" 或 "pull"

    行為矩陣:
        mode=all:    push 排除 private；pull 拉全部
        mode=select: push/pull 只含 include 清單（push 額外排除 private）
        mode=none:   push/pull 都排除全部 skills

    回傳:
        bool: True 表應排除
    """
    mode = config.get("mode", "all")
    include_list = config.get("include", [])
    private_list = config.get("private", [])

    if mode == "none":
        return True

    if mode == "select":
        if skill_name not in include_list:
            return True
        if direction == "push" and skill_name in private_list:
            return True
        return False

    # mode == "all"
    if direction == "push" and skill_name in private_list:
        return True
    return False


def _is_skill_path(rel_path: Path) -> str | None:
    """從相對路徑提取 skill 名稱（第一段為 skills/ 時）。

    回傳 skill 名稱或 None（非 skill 路徑）。
    """
    parts = rel_path.parts
    if len(parts) >= 2 and parts[0] == "skills":
        return parts[1]
    return None


def should_exclude(path: Path) -> bool:
    """檢查相對路徑是否應排除在 sync / hash 之外（大小寫不敏感）。

    契約：path 必須為「相對 claude_dir 的路徑」（非絕對路徑）。傳入絕對路徑會使
    path.parts 含 .claude 之外的目錄段（如根目錄各層），破壞 part-level 黑名單
    判斷的語意，故以 assert 強制此前提。

    判斷規則（任一命中即排除）：
      1. 檔名命中名稱黑名單（SYNC_EXCLUDE_ALL）——規則 4 的效能快速路徑，見下方說明
      2. 副檔名命中 EXCLUDE_SUFFIXES（含 .pem/.key 等憑證副檔名）
      3. 檔名前綴命中 EXCLUDE_NAME_PREFIXES（.env. / secret 變體）
      4. 路徑任一目錄段命中名稱黑名單（排除整個 hook-state/ secrets/ 目錄），
         或以 TOOL_ARTIFACT_DIR_SUFFIXES 結尾（<套件>.egg-info/）
      5. 路徑第一段命中 LOCAL_ONLY_ROOT_DIRS 或 PER_PROJECT_ROOT_DIRS（僅 root-anchored，避免誤殺 skill
         內部同名目錄如 skills/*/state/）

    規則 1 與規則 4 的關係：規則 1 是規則 4 的嚴格子集，不是第二種比對語意。
    path.name 恆為 path.parts 的末元素（例外僅 Path(".")
    與 Path("")，其 name 為空字串且不在黑名單內），故規則 1 命中必然蘊含規則 4
    命中。保留規則 1 的理由是 O(1) set lookup 可在最常見的「檔名直接命中」
    情境短路，免走規則 4 的 parts 逐段迴圈；移除規則 1 不改變任何判定結果，
    只損失這段短路效能。實測依據：2026-07-29 對全量 124851 個檔案比對兩條
    規則的判定結果，差異 0 筆。
    維護提醒：兩條規則語意同一、僅比對範圍寬窄不同，勿誤判為「同一集合被
    兩種語意消費」的維度混用而拆分黑名單（此類缺陷曾發生於 _CLEAN_EXCLUDE，
    教訓見 IMP-BAL-004）。
    """
    assert not path.is_absolute(), (
        f"should_exclude 要求相對 claude_dir 的路徑，收到絕對路徑：{path}"
    )
    name_lower = path.name.lower()
    if name_lower in _SYNC_EXCLUDE_ALL_LOWER:
        return True
    if path.suffix.lower() in _EXCLUDE_SUFFIXES_LOWER:
        return True
    if any(name_lower.startswith(prefix) for prefix in _EXCLUDE_NAME_PREFIXES_LOWER):
        return True
    if any(part.lower() in _SYNC_EXCLUDE_ALL_LOWER for part in path.parts):
        return True
    if any(
        part.lower().endswith(suffix)
        for part in path.parts
        for suffix in TOOL_ARTIFACT_DIR_SUFFIXES
    ):
        return True
    # root-anchored：僅第一段命中才排除（logs / state 通用名只在 .claude/ 根層為 runtime）
    parts = path.parts
    return bool(parts) and parts[0].lower() in _SYNC_EXCLUDE_ROOT_DIRS_LOWER


def is_preserved(rel: str, preserve: set[str] | frozenset[str]) -> bool:
    """判定相對 .claude/ 的檔案路徑是否受 sync-preserve.yaml 保護（push、pull 共用）。

    清單項目有兩種寫法：
    - 檔案路徑：與 rel 完全相同才命中。
    - 目錄路徑（含或不含結尾 /）：rel 位於該目錄之下即命中。比對以 `<項目>/`
      為前綴，`skills/foo` 不會誤命中 `skills/foobar/...`。

    改前 push、pull 各處比對點都是 `rel in preserve` 精確比對，目錄項對其下檔案
    永不命中（tarrragon/claude#50）。兩端共用本函式，判定不再分歧：pull 不覆寫、
    push 不推送的是同一組檔案。
    """
    if rel in preserve:
        return True
    for entry in preserve:
        prefix = entry.rstrip("/")
        if prefix and rel.startswith(prefix + "/"):
            return True
    return False


def preserve_touches_dir(rel_dir: str, preserve: set[str] | frozenset[str]) -> bool:
    """preserve 清單是否有項目等於、位於其下或涵蓋 rel_dir 目錄。

    供整批複製新目錄的捷徑判斷是否須改走逐檔判定（否則捷徑會繞過 is_preserved）。
    """
    for entry in preserve:
        prefix = entry.rstrip("/")
        if not prefix:
            continue
        if prefix == rel_dir or prefix.startswith(rel_dir + "/") or rel_dir.startswith(prefix + "/"):
            return True
    return False


def should_exclude_on_pull(path: Path) -> bool:
    """pull 方向的排除判定：should_exclude 加上只作用於 pull 的根層分類。"""
    parts = path.parts
    if parts and parts[0].lower() in PULL_ONLY_EXCLUDE_ROOT_DIRS:
        return True
    return should_exclude(path)


def compute_content_hash(claude_dir: Path) -> str:
    """遞迴計算 .claude/ 目錄的內容指紋（前 16 字元）。

    每個檔案產生 "相對路徑:sha256(內容)" 字串，
    所有字串排序後合併取總 sha256 前 16 字元。
    排除清單由 should_exclude 統一判定，確保 push / status 兩端指紋一致。

    改用 os.walk 並在下探前修剪 dirnames（而非 Path.rglob 後過濾結果），
    避免深入 hook-logs 等已排除目錄的完整樹——rglob 先枚舉全部路徑才過濾，
    仍須付出完整遍歷成本；os.walk 的 dirnames[:] = [...] 慣用法在下探前
    剔除，與 907 原始缺陷（排除清單存在但未在遍歷前剪枝）同構修法一致
    （見 hook-dependency-isolation-check-hook.py build_local_module_index）。
    """
    file_hashes: list[str] = []
    for dirpath, dirnames, filenames in os.walk(claude_dir):
        base = Path(dirpath)
        pruned_dirnames = []
        for dirname in dirnames:
            rel_dir = (base / dirname).relative_to(claude_dir)
            if should_exclude(rel_dir):
                continue
            pruned_dirnames.append(dirname)
        dirnames[:] = pruned_dirnames

        for filename in filenames:
            file_path = base / filename
            if file_path.is_symlink() or not file_path.is_file():
                continue
            rel = file_path.relative_to(claude_dir)
            if should_exclude(rel):
                continue
            content_hash = hashlib.sha256(file_path.read_bytes()).hexdigest()
            rel_posix = rel.as_posix()  # 統一使用正斜線，確保跨平台一致
            file_hashes.append(f"{rel_posix}:{content_hash}")

    file_hashes.sort()
    combined = "\n".join(file_hashes)
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()[:16]
