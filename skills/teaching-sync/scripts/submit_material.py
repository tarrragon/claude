#!/usr/bin/env python3
"""teaching-sync submit：把經驗材料送到公開的 tarrragon/blog issue。

送件端承擔公開風險：issue 公開後刪除收不回（可能已被索引），所以關卡放在
送出前。三道檢查依序執行，任一道不通過即拒送並列出位置：

0. 來源專案名判定：材料位於 cwd 以外的 repo、或自動偵測到的名稱為單一詞時，
   須以 --project-name 指定；收集到的名稱寫到 stderr
1. 機械掃描（全文 NFKC 正規化並去零寬字元後比對，跨行亦可命中）：
   來源專案名（依分隔符與駝峰拆詞，各種寫法變形皆擋）、本機路徑（含 ~/ 與 Windows 路徑）、ticket ID、
   非 blog 的 repo 名（各程式碼託管主機、帶 .git 或 #N 的裸 owner/repo）、email、
   user@host、SSH URL、會觸發 blog Action 的字樣（@claude，不分大小寫）
2. 換名測試自檢句：材料須含 `換名測試：<說明>` 一行
3. 身分欄位：每個 `主張 N` 標題之下都要有 `- 身分：`，值為 實測／讀碼推論／未驗證 之一

frontmatter 未閉合、或欄位仍是範本佔位字（`<…>`）同樣拒送。

通過後先比對 blog repo 既有 issue 的標題（同標題拒送），再以 gh 建立不存在的標籤與 issue，
成功時可把 issue 號回寫到送件端的來源票。回寫之後附帶列出既有送件的待回覆更正
（判定在 correction.py），不影響結束碼。

結束碼：0 送出成功（或 --dry-run 通過）；1 材料被關卡拒送、格式錯誤或已有同標題 issue；
3 gh 不可用（未安裝、未登入、無網路），可見降級；4 issue 已建立但回寫來源票失敗；
5 gh 可用但建立失敗（清單讀不到、建標籤或建 issue 失敗）。

測試替身：環境變數 TEACHING_SYNC_GH_BIN、TEACHING_SYNC_TICKET_BIN 指定
gh 與 ticket 執行檔路徑，未設定時用 PATH 上的 gh、ticket。
"""

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

BLOG_REPO = "tarrragon/blog"
LABEL_KEYS = ("form", "topic", "category")
IDENTITY_VALUES = ("實測", "讀碼推論", "未驗證")
SELF_CHECK_RE = re.compile(r"^換名測試[:：]\s*(\S.*)$", re.MULTILINE)
IDENTITY_RE = re.compile(r"^\s*-\s*身分[:：][ \t]*(.*)$")
CLAIM_HEADING_RE = re.compile(r"^#{2,4}[ \t]*主張[ \t]*\d+")
PLACEHOLDER_RE = re.compile(r"^<.*>$")
ISSUE_URL_RE = re.compile(r"/issues/(\d+)")

EXIT_REJECTED = 1
EXIT_DEGRADED = 3
EXIT_WRITEBACK_FAILED = 4
EXIT_CREATE_FAILED = 5

# 清單命令的回傳上限；issue 清單達到上限代表更早的 issue 沒有比對到
LIST_LIMIT = 1000

# 邊界一律用 ASCII 字元類別，不用 \b 與 \w：Python 的 \w 含中日韓文字，
# 中文緊鄰時 \b 不成立而整條規則落空（例：「見3.9.2-W1-123的」）。
_NAME = r"[A-Za-z0-9_.-]"
_NOT_AFTER_NAME = r"(?<![A-Za-z0-9_.-])"
# blog 豁免須確認 blog 之後不再接名稱字元，否則 tarrragon/blog-private 會被當成 blog 放行
_NOT_BLOG = r"(?!tarrragon/blog(?![A-Za-z0-9_.-]))"
_CODE_HOSTS = (
    r"(?:github\.com|gitlab\.com|bitbucket\.org|codeberg\.org|gitea\.com|git\.sr\.ht"
    r"|(?:git|gitlab|gitea)(?:\.[A-Za-z0-9-]+)+)"
)
# 套件版本標記（foo@latest、checkout@v4）不是 user@host
_VERSION_TAG = r"(?:v?\d[A-Za-z0-9.]*|latest|next|main|master|beta|alpha|canary|stable)"

# 掃描規則：(類別, 樣式)。專案名規則依執行環境動態加入，見 build_scan_rules。
STATIC_SCAN_RULES = (
    (
        "本機路徑",
        re.compile(_NOT_AFTER_NAME + r"/(?:Users|home|private|opt|Volumes|mnt)/[^\s/]+"),
    ),
    ("本機路徑", re.compile(r"(?<![A-Za-z0-9_~])~/[^\s]*")),
    ("本機路徑", re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:\\[^\s\\]+")),
    ("ticket ID", re.compile(r"(?<![A-Za-z0-9.])\d+\.\d+\.\d+-W\d+-\d+(?![A-Za-z0-9])")),
    # 最後一段以字母開頭，套件版本（node@20.1.0）才不會被當成 email；IPv4 主機由下一條接手
    ("email", re.compile(r"[A-Za-z0-9_.+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z][A-Za-z0-9-]*")),
    (
        "user@host",
        re.compile(r"(?<![A-Za-z0-9_.+-])[A-Za-z0-9_.+-]+@\d{1,3}(?:\.\d{1,3}){3}(?!\d|\.\d)"),
    ),
    # blog repo 的 claude.yml 以 issue 標題或內文含此字樣啟動 Action；GitHub 的 contains 不分大小寫
    ("會觸發 blog Action 的字樣", re.compile("@claude", re.IGNORECASE)),
    (
        "user@host",
        re.compile(
            r"(?<![A-Za-z0-9_./+-])[A-Za-z0-9_.-]+@(?!" + _VERSION_TAG + r"(?![A-Za-z0-9-]))"
            r"[A-Za-z0-9-]+(?![A-Za-z0-9_.@-])"
        ),
    ),
    (
        "SSH URL",
        re.compile(r"ssh://[^\s]+|" + _NOT_AFTER_NAME + _NAME + r"+@[A-Za-z0-9.-]+:" + _NAME + r"+/" + _NAME + r"+"),
    ),
    (
        "非 blog 的 repo 名",
        re.compile(
            _NOT_AFTER_NAME + r"(?:github\.com/)?tarrragon/(?!blog(?![A-Za-z0-9_.-]))" + _NAME + r"+",
            re.IGNORECASE,
        ),
    ),
    (
        "非 blog 的 repo 名",
        re.compile(
            _NOT_AFTER_NAME + _CODE_HOSTS + "/" + _NOT_BLOG + _NAME + r"+/" + _NAME + r"+",
            re.IGNORECASE,
        ),
    ),
    # 裸 owner/repo 只在帶 .git 或 #issue 號時判定：一般散文的「A/B」寫法與 repo 名同形，無從區分
    (
        "非 blog 的 repo 名",
        re.compile(
            r"(?<![A-Za-z0-9_./:@-])" + _NOT_BLOG
            + _NAME + r"+/[A-Za-z0-9_-]+(?:\.git(?![A-Za-z0-9_])|#\d+)",
            re.IGNORECASE,
        ),
    ),
)


def log(message: str) -> None:
    sys.stderr.write(f"[teaching-sync submit] {message}\n")


def split_frontmatter(text: str) -> tuple[dict, str]:
    """拆出 `---` 包住的 frontmatter（只支援 key: value 單行），回傳 (欄位, 內文)。

    值外層成對的單引號或雙引號會去除，避免引號進到標籤。
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    for end, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            fields = {}
            for raw in lines[1:end]:
                key, sep, value = raw.partition(":")
                if sep:
                    value = value.strip()
                    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                        value = value[1:-1]
                    fields[key.strip()] = value
            return fields, "\n".join(lines[end + 1 :]).strip() + "\n"
    return {}, text


def has_unclosed_frontmatter(text: str) -> bool:
    """首行為 `---` 而之後沒有結尾的 `---`。"""
    lines = text.splitlines()
    return bool(lines) and lines[0].strip() == "---" and all(line.strip() != "---" for line in lines[1:])


def git_output(cwd: Path, args: list[str], report: bool = False) -> str | None:
    """執行唯讀 git 命令，失敗時回傳 None。

    不在 repo 內、沒有 origin 屬正常情況，預設不寫 stderr；report=True 用於
    「已確認在 repo 內、理應成功」的命令，失敗時寫 stderr，不靜默吞掉。
    """
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"執行 git {' '.join(args)} 失敗：{exc}")
        return None
    if result.returncode != 0:
        if report:
            log(f"git {' '.join(args)} 失敗（結束碼 {result.returncode}）：{result.stderr.strip()}")
        return None
    return result.stdout.strip() or None


def repo_common_dir(path: Path) -> Path | None:
    """回傳 path 所在 repo 的 git common dir（主 checkout 與其 worktree 相同）；不在 repo 內回傳 None。

    不用 --path-format=absolute（git 2.31 才有），改把相對輸出接到 path 上解析。
    """
    common = git_output(path, ["rev-parse", "--git-common-dir"])
    if not common:
        return None
    return (path / common).resolve()


def detect_project_names(cwd: Path) -> list[str]:
    """收集來源專案名：toplevel 目錄名、主 checkout 目錄名、origin remote 的 repo 名。

    worktree 的 toplevel 目錄名常帶分支後綴，只取它會漏掉主 repo 名，所以三者都收。
    """
    names = []
    toplevel = git_output(cwd, ["rev-parse", "--show-toplevel"])
    if toplevel:
        names.append(Path(toplevel).name)
        common_dir = repo_common_dir(cwd)
        if common_dir:
            names.append(common_dir.parent.name)
        else:
            log(f"無法取得 {cwd} 的 git common dir，主 checkout 目錄名未收集")
    remote = git_output(cwd, ["remote", "get-url", "origin"])
    if remote:
        names.append(re.sub(r"\.git$", "", remote.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]))
    return [name for name in dict.fromkeys(names) if name]


_ZERO_WIDTH_RE = re.compile("[\u200b-\u200d\u2060\ufeff\u00ad]")
_CAMEL_TOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
# 名稱各詞之間允許的分隔：空白（含換行，涵蓋跨行切半）、底線、連字號、點，或不分隔（駝峰）
_NAME_SEPARATOR = r"[\s_.\-]*"


def normalize_for_scan(text: str) -> str:
    """NFKC 正規化（全形轉半形）並移除零寬字元；只用於掃描，不改送出內容。"""
    return _ZERO_WIDTH_RE.sub("", unicodedata.normalize("NFKC", text))


def name_tokens(name: str) -> list[str]:
    """把專案名依分隔符與駝峰拆成小寫詞：acme-shop、acme_shop、AcmeShop 都得到 [acme, shop]。"""
    tokens = []
    for part in re.split(r"[^A-Za-z0-9]+", normalize_for_scan(name)):
        tokens += [token.lower() for token in _CAMEL_TOKEN_RE.findall(part)]
    return tokens


def is_single_word(name: str) -> bool:
    return len(name_tokens(name)) <= 1


def project_name_pattern(name: str) -> re.Pattern | None:
    """多詞名稱以任意分隔比對各詞序列；單一詞以 ASCII 詞界比對，避免擋到含該字串的其他詞。"""
    tokens = name_tokens(name)
    if not tokens:
        return None
    if len(tokens) == 1:
        return re.compile(r"(?<![A-Za-z0-9])" + re.escape(tokens[0]) + r"(?![A-Za-z0-9])", re.IGNORECASE)
    return re.compile(_NAME_SEPARATOR.join(re.escape(token) for token in tokens), re.IGNORECASE)


def build_scan_rules(project_names: list[str]) -> list[tuple[str, re.Pattern]]:
    rules = []
    for name in project_names:
        if not name or name.lower() == "blog":
            continue
        pattern = project_name_pattern(name)
        if pattern is not None:
            rules.append(("來源專案名", pattern))
    return rules + list(STATIC_SCAN_RULES)


def scan_material(text: str, rules: list[tuple[str, re.Pattern]]) -> list[str]:
    """回傳命中清單，每筆為 `第 N 行 [類別] 命中字面`。

    掃描對象是正規化後的全文（不逐行切開），跨行的命中也找得到；行號取命中起點。
    正規化不增減換行，行號與原文一致。
    """
    normalized = normalize_for_scan(text)
    hits = []
    for category, pattern in rules:
        for match in pattern.finditer(normalized):
            lineno = normalized.count("\n", 0, match.start()) + 1
            literal = match.group(0).replace("\n", "\\n")
            hits.append((lineno, f"第 {lineno} 行 [{category}] {literal}"))
    return [hit for _, hit in sorted(hits, key=lambda item: item[0])]


def resolve_project_names(cwd: Path, material: Path, explicit: list[str]) -> tuple[list[str], list[str]]:
    """決定要擋的來源專案名，回傳 (名稱, 拒送理由)。

    - 材料位於 cwd 以外的 repo：cwd 偵測到的名稱不是來源專案，未以 --project-name 指定即拒送；
      該 repo 的名稱一併收進掃描
    - 自動偵測到的單一詞名稱（app、api、claude）無法與一般用字區分：未指定 --project-name
      即拒送並要求指定；指定後不再自動套用這些單一詞
    """
    problems = []
    names = detect_project_names(cwd)
    material_dir = material.resolve().parent
    material_common = repo_common_dir(material_dir)
    if material_common is not None and material_common != repo_common_dir(cwd):
        names += detect_project_names(material_dir)
        if not explicit:
            problems.append(
                f"材料位於 cwd 以外的 repo（{material_common.parent.name}），cwd 偵測到的名稱不是來源專案；"
                "請以 --project-name 指定來源專案名"
            )
    names = list(dict.fromkeys(names))
    single = [name for name in names if is_single_word(name) and name.lower() != "blog"]
    if single and not explicit:
        problems.append(
            f"自動偵測的專案名 {'、'.join(single)} 為單一詞，無法與一般用字區分；"
            "請以 --project-name 指定要擋的名稱（要擋它本身就把它寫進 --project-name）"
        )
    if explicit:
        names = [name for name in names if not is_single_word(name)]
    return list(dict.fromkeys(list(explicit) + names)), problems


def check_identity_fields(text: str) -> list[str]:
    """每條主張須有身分欄位且值屬允許值；完全沒有身分欄位也算缺漏。行號以全文計。"""
    problems = []
    found = 0
    lines = text.splitlines()
    for lineno, line in enumerate(lines, start=1):
        match = IDENTITY_RE.match(line)
        if not match:
            continue
        found += 1
        value = match.group(1).strip()
        if value not in IDENTITY_VALUES:
            shown = value or "（空白）"
            problems.append(f"第 {lineno} 行身分欄位為 {shown}，須為 {'／'.join(IDENTITY_VALUES)}")
    # 每個主張標題到下一個主張標題（或檔尾）之間要有身分行；值是否合法由上面逐行檢查
    claims = [index for index, line in enumerate(lines) if CLAIM_HEADING_RE.match(line)]
    for start, end in zip(claims, claims[1:] + [len(lines)]):
        if not any(IDENTITY_RE.match(line) for line in lines[start + 1 : end]):
            problems.append(f"第 {start + 1} 行的主張沒有身分欄位")
    if found == 0:
        problems.append("材料沒有任何 `- 身分：` 欄位，每條主張都要標身分")
    return problems


def check_material(text: str, project_names: list[str]) -> tuple[dict, str, list[str]]:
    """執行全部送出前關卡，回傳 (frontmatter, 內文, 拒送理由清單)。"""
    fields, body = split_frontmatter(text)
    problems = []
    required = ("title",) + LABEL_KEYS
    if has_unclosed_frontmatter(text):
        problems.append("frontmatter 沒有結尾的 ---")
    else:
        missing = [key for key in required if not fields.get(key)]
        if missing:
            problems.append(f"frontmatter 缺欄位：{', '.join(missing)}")
    problems += [
        f"frontmatter 欄位 {key} 仍是範本佔位字：{fields[key]}"
        for key in required
        if PLACEHOLDER_RE.match(fields.get(key, ""))
    ]
    problems += [f"機械掃描命中：{hit}" for hit in scan_material(text, build_scan_rules(project_names))]
    if not SELF_CHECK_RE.search(body):
        problems.append("缺換名測試自檢句：需有一行 `換名測試：<把專案名換掉後本文仍成立的說明>`")
    problems += check_identity_fields(text)
    return fields, body, problems


def run_tool(binary_env: str, default: str, args: list[str]) -> subprocess.CompletedProcess | None:
    """執行外部命令；執行檔不存在或逾時時寫 stderr 並回傳 None。"""
    binary = os.environ.get(binary_env, default)
    try:
        return subprocess.run([binary, *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"無法執行 {binary}：{exc}")
        return None


def gh(args: list[str]) -> subprocess.CompletedProcess | None:
    return run_tool("TEACHING_SYNC_GH_BIN", "gh", args)


def preflight_gh() -> str | None:
    """gh 可用時回傳 None，否則回傳不可用原因。"""
    result = gh(["auth", "status"])
    if result is None:
        return "找不到 gh 執行檔（請安裝 GitHub CLI）"
    if result.returncode != 0:
        return f"gh 未登入或無法連線：{(result.stderr or result.stdout).strip()}"
    return None


def list_blog(kind: str, json_fields: str, *extra: str) -> tuple[list | None, str]:
    """執行 `gh <kind> list` 讀 blog repo 清單，回傳 (項目, 錯誤訊息)；讀不到時項目為 None。"""
    args = [kind, "list", "-R", BLOG_REPO, *extra, "--limit", str(LIST_LIMIT), "--json", json_fields]
    result = gh(args)
    if result is None or result.returncode != 0:
        detail = "" if result is None else (result.stderr or result.stdout).strip()
        return None, f"讀不到 {kind} 清單：{detail}"
    try:
        items = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        return None, f"{kind} 清單格式無法解析：{exc}"
    if not isinstance(items, list):
        return None, f"{kind} 清單格式不符"
    return items, ""


def find_existing_issue(title: str) -> tuple[int | None, str]:
    """回傳 (同標題的 issue 號, 錯誤訊息)；沒有同標題時兩者為 (None, "")。

    用清單而不用搜尋：搜尋索引有延遲，剛建立的 issue 查不到。
    """
    issues, error = list_blog("issue", "number,title", "--state", "all")
    if issues is None:
        return None, error
    if len(issues) >= LIST_LIMIT:
        log(f"同標題檢查只比對最近 {LIST_LIMIT} 筆 issue")
    wanted = title.strip()
    return next((issue["number"] for issue in issues if issue["title"].strip() == wanted), None), ""


def create_missing_labels(labels: list[str]) -> str:
    """只建立 blog repo 沒有的標籤（不分大小寫），既有標籤不改寫；回傳錯誤訊息，成功為空字串。"""
    existing, error = list_blog("label", "name")
    if existing is None:
        return error
    names = {label["name"].casefold() for label in existing}
    for label in labels:
        if label.casefold() in names:
            continue
        result = gh(["label", "create", label, "-R", BLOG_REPO])
        if result is None or result.returncode != 0:
            detail = "" if result is None else (result.stderr or result.stdout).strip()
            return f"建立標籤 {label} 失敗：{detail}"
    return ""


def create_issue(fields: dict, body: str) -> tuple[int | None, str]:
    """建缺少的標籤並發 issue，回傳 (issue 號, 錯誤訊息)。"""
    labels = [f"{key}:{fields[key]}" for key in LABEL_KEYS]
    error = create_missing_labels(labels)
    if error:
        return None, error
    args = ["issue", "create", "-R", BLOG_REPO, "--title", fields["title"], "--body", body]
    for label in labels:
        args += ["--label", label]
    result = gh(args)
    if result is None:
        # 逾時等情況沒拿到 gh 的結果，issue 可能已建立
        return None, "gh issue create 失敗：結果不明，先到 issue 清單確認再重跑"
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        return None, f"gh issue create 失敗：{detail}"
    match = ISSUE_URL_RE.search(result.stdout)
    if not match:
        return None, f"gh 未回傳 issue URL：{result.stdout.strip()}"
    return int(match.group(1)), ""


def write_back(source_ticket: str, issue_number: int) -> bool:
    """把 issue 號回寫到送件端來源票的 Solution；公開 issue 端不帶任何專案識別。"""
    entry = f"blog 送件：{BLOG_REPO}#{issue_number}"
    result = run_tool(
        "TEACHING_SYNC_TICKET_BIN",
        "ticket",
        ["track", "append-log", source_ticket, "--section", "Solution", entry],
    )
    if result is None or result.returncode != 0:
        detail = "" if result is None else (result.stderr or result.stdout).strip()
        log(f"issue #{issue_number} 已建立，但回寫 {source_ticket} 失敗：{detail}")
        log(f"請手動執行：ticket track append-log {source_ticket} --section Solution \"{entry}\"")
        return False
    return True


def log_duplicate_title(number: int, source_ticket: str | None) -> None:
    ticket = source_ticket or "<來源票>"
    log(
        f"未送出：已有同標題的 issue #{number}。前次送件若沒有回寫來源票，執行："
        f"ticket track append-log {ticket} --section Solution \"blog 送件：{BLOG_REPO}#{number}\"；"
        "確實要另開一則時改標題"
    )


def report_pending_replies() -> None:
    """列出本專案既有送件的待回覆更正；0 則時不輸出，查不到時寫 stderr。"""
    # correction 在模組層匯入本檔，延遲匯入以避免循環
    from correction import find_submissions, pending_comments, repo_root

    pending, unread = {}, []
    for number in sorted(find_submissions(repo_root(Path.cwd()))):
        comments = pending_comments(number)
        if comments is None:
            unread.append(f"#{number}")
        elif comments:
            pending[number] = len(comments)
    if pending:
        print("待回覆更正（以 `/teaching-sync correct` 處理）：")
        for number, count in pending.items():
            print(f"  - {BLOG_REPO}#{number}：{count} 則")
    if unread:
        log(f"待回覆更正：未查（{'、'.join(unread)} 的留言讀取失敗）")


def report_pending_replies_safely() -> None:
    """附帶查詢的例外不改變送件的結束碼。"""
    try:
        report_pending_replies()
    except Exception as exc:
        log(f"待回覆更正：未查（{type(exc).__name__}: {exc}）")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="把經驗材料送到 tarrragon/blog issue")
    parser.add_argument("material", type=Path, help="材料檔（格式見 templates/blog-material.md）")
    parser.add_argument("--source-ticket", help="送件成功後回寫 issue 號的來源票 ID")
    parser.add_argument(
        "--project-name",
        action="append",
        default=[],
        help="額外禁止出現的專案名（可重複）；git toplevel 目錄名會自動加入",
    )
    parser.add_argument("--dry-run", action="store_true", help="只跑關卡，不發 issue")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        text = args.material.read_text(encoding="utf-8")
    except OSError as exc:
        log(f"讀不到材料檔 {args.material}：{exc}")
        return EXIT_REJECTED

    project_names, name_problems = resolve_project_names(Path.cwd(), args.material, args.project_name)
    if not project_names and not name_problems:
        log("拒送：無法判定來源專案名（不在 git repo 內），請以 --project-name 指定")
        return EXIT_REJECTED
    log(f"來源專案名：{'、'.join(project_names) or '（無）'}")

    fields, body, problems = check_material(text, project_names)
    problems = name_problems + problems
    if problems:
        log(f"拒送：{len(problems)} 項未通過送出前關卡")
        for problem in problems:
            log(f"  - {problem}")
        return EXIT_REJECTED
    if args.dry_run:
        print(f"[dry-run] 關卡通過：{fields['title']}")
        return 0

    reason = preflight_gh()
    if reason:
        log(f"未送出：{reason}")
        return EXIT_DEGRADED
    duplicate, error = find_existing_issue(fields["title"])
    if duplicate is not None:
        log_duplicate_title(duplicate, args.source_ticket)
        return EXIT_REJECTED
    issue_number = None
    if not error:
        issue_number, error = create_issue(fields, body)
    if issue_number is None:
        log(f"未送出：{error}")
        return EXIT_CREATE_FAILED
    print(f"已送出：{BLOG_REPO}#{issue_number}")
    # 先回寫再查詢：issue 已公開，查詢期間被中斷也要在來源票留下紀錄
    written = not args.source_ticket or write_back(args.source_ticket, issue_number)
    report_pending_replies_safely()
    return 0 if written else EXIT_WRITEBACK_FAILED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
