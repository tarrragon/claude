"""自動提交最終失敗時的接手標記（pending commit）。

寫入端（CLI 的提交失敗分支）留下標記，Stop hook（ticket-md-auto-commit）依標記
兜底提交後刪除。標記放在 git common dir 的 ``ticket-pending/``：跨 worktree 共用
且不入庫。

``kind=index-sync`` 是另一種標記：提交已成功、共用 index 同步失敗，只需重做同步
（``git_ops.resync_pending_index``），不可拿去提交。

只用標準函式庫：Stop hook 的 uv script 環境沒有 skill 的第三方相依。
所有函式不拋例外，失敗寫 stderr。
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

KIND_COMMIT = "commit"
KIND_INDEX_SYNC = "index-sync"
_DIR_NAME = "ticket-pending"
_GIT_TIMEOUT = 10
_REQUIRED_KEYS = ("ticket_id", "repo", "paths")

# 測試 seam：None 走 git common dir；非 None 時作為標記目錄（conftest 導向 tmp）。
_PENDING_DIR: Optional[str] = None


def _warn(message: str) -> None:
    sys.stderr.write(f"[WARNING] {message}\n")


def _git(cwd: Optional[str], *args: str) -> str:
    """回傳 stdout；非 0 結束碼拋 OSError（含 cwd 不存在）。"""
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=_GIT_TIMEOUT,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git {args[0]} 失敗")
    return result.stdout


def _marker_dir(cwd: Optional[str]) -> Path:
    if _PENDING_DIR is not None:
        return Path(_PENDING_DIR)
    common = _git(cwd, "rev-parse", "--git-common-dir").strip()
    return Path(os.path.abspath(os.path.join(cwd or os.getcwd(), common))) / _DIR_NAME


def _merge_text(old: str, new: str) -> str:
    """相同的行只留一份；old 為空時保留 new 原樣（含空行）。"""
    if not old or not new:
        return old or new
    known = set(old.splitlines())
    added = [ln for ln in new.splitlines(keepends=True) if ln.strip() and ln.rstrip("\n") not in known]
    return old + "".join(added)


def _current_session_id() -> str:
    try:
        from .lease import resolve_current_session_id

        return resolve_current_session_id() or ""
    except Exception as exc:  # session 歸屬取不到時仍須留標記
        _warn(f"接手標記無法解析 session_id：{exc}")
        return ""


def write(
    ticket_id: str,
    paths: Sequence[str],
    message: str,
    append_lines: Optional[Dict[str, str]] = None,
    kind: str = KIND_COMMIT,
    repo: Optional[str] = None,
) -> bool:
    """寫入或合併一筆標記；回傳是否寫入成功。

    所屬 repo 由 ``repo`` 指定；未給時依 ``paths`` 第一項的目錄解析（該目錄須存在）。
    同名標記屬另一個 checkout 時改用帶 repo 摘要的檔名，不合併。
    """
    try:
        absolute = [os.path.abspath(str(p)) for p in paths]
        cwd = repo or os.path.dirname(absolute[0])
        repo = _git(cwd, "rev-parse", "--show-toplevel").strip()
        directory = _marker_dir(cwd)
        target = directory / f"{ticket_id}-{kind}.json"
        old = _read(target) if target.exists() else None
        if old and old["repo"] != repo:
            digest = hashlib.sha1(repo.encode("utf-8")).hexdigest()[:8]
            target = directory / f"{ticket_id}-{digest}-{kind}.json"
            old = _read(target) if target.exists() else None
        lines: Dict[str, str] = dict(old.get("append_lines", {})) if old else {}
        for path, text in (append_lines or {}).items():
            key = os.path.abspath(str(path))
            lines[key] = _merge_text(lines.get(key, ""), text)
        data = {
            "ticket_id": ticket_id,
            "kind": kind,
            "repo": repo,
            "paths": list(dict.fromkeys([*(old["paths"] if old else []), *absolute])),
            "append_lines": lines,
            "session_id": _current_session_id(),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        # index-sync 不寫 message：不認得 kind 的舊版讀取端會因缺欄位拒收，
        # 不會把它當成待提交標記而提交工作區現況
        if kind != KIND_INDEX_SYNC:
            data["message"] = message
        directory.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(f".{os.getpid()}.tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, target)
        return True
    except (OSError, IndexError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        _warn(f"接手標記寫入失敗（{ticket_id}）：{exc}")
        return False


def _read(path: Path) -> Optional[dict]:
    """讀一筆標記；讀不到或內容不符回傳 None 並寫 stderr。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _warn(f"接手標記讀取失敗（{path}）：{exc}")
        return None
    required = _REQUIRED_KEYS
    if isinstance(data, dict) and data.get("kind") != KIND_INDEX_SYNC:
        required = (*required, "message")
    if not isinstance(data, dict) or any(not data.get(k) for k in required):
        _warn(f"接手標記讀取失敗（{path}）：缺少必要欄位")
        return None
    return data


def list_markers(cwd: Optional[str] = None) -> List[Tuple[Path, dict]]:
    """列舉可讀的標記；目錄不存在或不在 repo 時回傳空清單。"""
    try:
        directory = _marker_dir(cwd)
        files = sorted(directory.glob("*.json"))
    except (OSError, subprocess.SubprocessError) as exc:
        _warn(f"接手標記讀取失敗：{exc}")
        return []
    loaded = ((path, _read(path)) for path in files)
    return [(path, data) for path, data in loaded if data is not None]


def delete(path: Path) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError as exc:
        _warn(f"接手標記刪除失敗（{path}）：{exc}")


def unrecorded_lines(repo: str, path: str, text: str) -> str:
    """剔除 HEAD 版本已有的行；沒有非空白行剩下時回傳空字串。

    使用者照補救指令整檔提交後，不剔除會再插入一次同一行。沒有任何行被剔除時
    原樣回傳（保留日期區塊的空行）。
    """
    try:
        relative = os.path.relpath(path, repo).replace(os.sep, "/")
        head = set(_git(repo, "show", f"HEAD:{relative}").splitlines())
    except (OSError, ValueError, subprocess.SubprocessError):
        return text  # HEAD 沒有此檔
    meaningful = [ln for ln in text.splitlines(keepends=True) if ln.strip()]
    remaining = [ln for ln in meaningful if ln.rstrip("\n") not in head]
    if len(remaining) == len(meaningful):
        return text
    return "".join(remaining)
