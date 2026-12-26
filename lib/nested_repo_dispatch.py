"""判定派發 prompt 的目標是否全在巢狀子 repo 的 linked worktree。

根 repo 目錄下另有獨立 git repo（子 repo）時，隔離 worktree 建在根 repo，代理人寫不到
子 repo；這種派發改為不帶 isolation，目標寫子 repo 的 linked worktree 絕對路徑。
派發守衛與票號驗證 hook 共用本模組的判定。
"""

import os
import re
from collections import namedtuple
from pathlib import Path
from typing import List, Optional

from lib.checkout_identity import common_dir, owning_checkout_root, strip_root_prefix
from lib.git_utils import get_current_branch, is_protected_branch
from lib.hook_base import get_main_checkout_root

NestedCheckout = namedtuple("NestedCheckout", "worktree main_root branch is_linked")

_DELIMITERS = r"\s`'\"<>()\[\]{},;|，。；：、（）「」『』〈〉"
# URL 只認 ASCII 字元：用 \S+ 會把全形標點或中文之後的寫入目標一起剝掉（漏放）
_URL = re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://[A-Za-z0-9._~:/?#@!$&*+=%-]+")
# 收尾命令以環境變數指定子 repo 的票庫，該路徑不是寫入目標
_ENV_ROOT = re.compile(rf"\bCLAUDE_PROJECT_DIR=[\"']?[^{_DELIMITERS}]+")
# lookbehind 只列 ASCII：\w 含中文字，緊鄰中文的根 repo 路徑會抓不到（漏放）
_ABSOLUTE_PATH = re.compile(rf"(?<![A-Za-z0-9_./~\\-])(?:[A-Za-z]:)?/[^{_DELIMITERS}]+")

# 以下供「合格目標之外是否還有認不出的路徑寫法」的檢查使用
_CHUNK_SPLIT = re.compile(rf"[{_DELIMITERS}！？]+")
# 一般網址只認 http(s)；不含逗號與「:/」，避免把緊接的第二個目標一起吞掉
_WEB_URL = re.compile(r"(?<![A-Za-z0-9+.-])https?://(?:[A-Za-z0-9._~/?#@&=+%-]|:(?!/))+")
_ENV_ASSIGN = re.compile(rf"(?<![A-Za-z0-9_])CLAUDE_PROJECT_DIR=([\"']?)([^{_DELIMITERS}]+)\1")
_TICKET_FILE = re.compile(r"(?:^|/)docs/work-logs/(?:[^/]+/)*tickets/[^/]+\.md$")
_SLASH_COMMAND = re.compile(r"/[A-Za-z][A-Za-z0-9_:-]*")


def _owner(path: str) -> Optional[str]:
    return owning_checkout_root(os.path.join(os.path.realpath(path), "x"))


def nested_checkout(path: str, project_root: str, logger) -> Optional[NestedCheckout]:
    """path 所屬的子 repo checkout；屬於根 repo、不在根 repo 目錄下或判定失敗時回 None。"""
    root = get_main_checkout_root(project_root)
    owner = _owner(path)
    if root is None or owner is None:
        return None
    main_root = get_main_checkout_root(owner)
    if main_root is None or common_dir(owner) == common_dir(str(root)):
        return None
    real_root = os.path.realpath(root)
    if any(strip_root_prefix(os.path.realpath(p), real_root) is None for p in (main_root, owner)):
        return None
    branch = get_current_branch(cwd=owner)
    if not branch:
        logger.warning("子 repo checkout 的分支查詢失敗或為 detached HEAD，視為不符：%s", owner)
        return None
    is_linked = os.path.realpath(owner) != os.path.realpath(main_root)
    return NestedCheckout(owner, Path(main_root), branch, is_linked)


def absolute_paths(prompt: str) -> List[str]:
    """prompt 內的絕對路徑；最上層目錄不存在者（/ticket 等斜線指令、佔位路徑）不算。"""
    text = _ENV_ROOT.sub(" ", _URL.sub(" ", prompt or ""))
    found = [m.group(0).rstrip(".:") for m in _ABSOLUTE_PATH.finditer(text)]
    return [p for p in found if os.path.isdir("/".join(p.split("/")[:2]))]


def _is_pass_through(path: str, root: str) -> bool:
    """不靠本判定就放行的類別：根 repo 的 .claude/ 路徑、票面路徑。"""
    is_absolute = path.startswith("/")
    rel = strip_root_prefix(path, root) if is_absolute else path
    if rel is None:
        return False
    has_parent_ref = ".." in rel.split("/")
    # 絕對路徑的 .claude/ 沿用字面比對；相對寫法含 .. 可跳出 .claude/，不放行
    if rel.startswith(".claude/") and (is_absolute or not has_parent_ref):
        return True
    return not has_parent_ref and _TICKET_FILE.search(rel) is not None


def _non_ascii_names_exist(path: str) -> bool:
    """含非 ASCII 字元的路徑段必須真的存在：否則是中文敘述黏在路徑後，其後可能藏另一個目標。"""
    parts = path.split("/")
    return all(part.isascii() or os.path.exists("/".join(parts[:i + 1])) for i, part in enumerate(parts))


def _unresolved_paths(prompt: str, found: NestedCheckout, root: str) -> List[str]:
    """prompt 內的路徑樣字串中，解析不到合格 worktree、也不屬放行類別者。"""
    sub_root = os.path.realpath(found.main_root)

    def _strip_sub_env(match) -> str:
        # 只有指向該子 repo 主目錄的賦值是收尾命令的票庫指定
        return " " if os.path.realpath(match.group(2).rstrip(".:")) == sub_root else match.group(0)

    text = _ENV_ASSIGN.sub(_strip_sub_env, _WEB_URL.sub(" ", prompt or ""))
    unresolved = []
    for chunk in _CHUNK_SPLIT.split(text):
        if "/" not in chunk and "\\" not in chunk:
            continue
        token = re.sub(r"^(?:[^\x00-\x7f]|\*)+", "", chunk).rstrip(".:*")
        if token == "/" or _is_pass_through(token, root):
            continue
        if token.startswith("/"):
            if _SLASH_COMMAND.fullmatch(token) and not os.path.exists(token):
                continue
            if _owner(token) == found.worktree and _non_ascii_names_exist(token):
                continue
        unresolved.append(chunk)
    return unresolved


def resolve_nested_target(prompt: str, project_root: str, logger) -> Optional[NestedCheckout]:
    """prompt 的路徑全部屬於同一個子 repo 的非保護分支 linked worktree 時回傳它。"""
    root = str(get_main_checkout_root(project_root) or project_root)
    targets = [p for p in absolute_paths(prompt) if not _is_pass_through(p, root)]
    if not targets:
        logger.info("子 repo 派發判定：不符（沒有絕對路徑目標）")
        return None
    # 先比對所屬 checkout 再查分支：整個判定最多一次 git 呼叫，不隨路徑數增加
    found = nested_checkout(targets[0], project_root, logger) if len({_owner(p) for p in targets}) == 1 else None
    if found is None:
        logger.info("子 repo 派發判定：不符（目標不屬於同一個子 repo checkout）：%s", targets)
        return None
    if not found.is_linked or is_protected_branch(found.branch):
        logger.info("子 repo 派發判定：不符（linked=%s branch=%s）：%s", found.is_linked, found.branch, found.worktree)
        return None
    unresolved = _unresolved_paths(prompt, found, root)
    if unresolved:
        logger.info("子 repo 派發判定：不符（子 repo 派發的目標請全部寫成該 worktree 內的絕對路徑）：%s", unresolved)
        return None
    logger.info("子 repo 派發判定：符合，worktree=%s branch=%s", found.worktree, found.branch)
    return found
