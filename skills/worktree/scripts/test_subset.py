"""測試檔子集選擇：S2b + 有界匯入遞移（自 merge_gate 拆出，葉模組，不匯入 merge_gate）。

merge_gate 自本模組匯入並重新匯出公開名稱，既有 `merge_gate.select_test_files` 等呼叫路徑不變。
"""

import os
import posixpath
import re
from collections import Counter
from pathlib import Path
from typing import Callable, Optional


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""  # 掃描中途消失或不可讀：視為不匯入 lib，不影響其他檔


_SKIP_DIRS = {".git", ".venv", "node_modules", "worktrees", ".dart_tool", "build", "__pycache__"}


# ---------- 測試檔子集選擇：S2b + 有界匯入遞移（經 plan_test_subsets 接進閘門關鍵路徑） ----------
#
# S2b：改動的測試檔、直接匯入或以檔名提及改動檔的測試檔、檔名對應（test_<stem>*.py）
# 的測試檔；受影響的 conftest 展開其目錄。S2b 只看直接參照，漏抓「測試 → 中介模組 →
# 改動模組」的遞移呼叫（已發生實例：改 ticket_system/lib/version.py，紅燈出在只匯入
# commands/create.py 的測試）。本段在 S2b 之上沿匯入邊往上走 depth 層：只沿匯入邊、
# 不沿檔名提及，第 2 層以後觸及的 conftest 不展開目錄——兩者都會讓高扇入模組的改動
# 退化成近全套件。depth 預設 2：補上鏈長 2 的盲區所需的最小值；歷史十個合併的量測中
# 選中檔總數 k=2 比 k=1 多約 9%，k=3 多約 18%，無界多約 32%。

TEST_SUBSET_IMPORT_DEPTH = 2
_SOURCE_SCAN_ROOT = ".claude"
# from 匯入的名稱可為多行括號（內含註解）、反斜線續行或單行
_PY_IMPORT = re.compile(
    r"^\s*(?:from\s+([.\w]+)\s+import\s+(\((?:[^()#]|#[^\n]*\n)*\)|(?:\\\n|[^\n#])+)|import\s+([^\n#]+))", re.MULTILINE)
_IMPORT_NOISE = re.compile(r"#[^\n]*|[()\\]")


def scan_sources(root: str, read_text: Optional[Callable[[Path], str]] = None) -> tuple:
    """掃描快照 .claude/ 下的檔案，回傳（全部檔案相對路徑, {.py 相對路徑: 文字}）。

    匯入圖與檔名提及共用的單一掃描入口；略過 _SKIP_DIRS（含 worktrees、.venv）。
    read_text 可注入讀檔函式（merge_gate 轉傳自身的 _read_text，維持其模組層替換點）。
    """
    read_text = read_text or _read_text
    base = Path(root)
    paths, texts = [], {}
    for dirpath, dirnames, filenames in os.walk(base / _SOURCE_SCAN_ROOT):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for name in filenames:
            full = Path(dirpath) / name
            rel = full.relative_to(base).as_posix()
            paths.append(rel)
            if name.endswith(".py"):
                texts[rel] = read_text(full)
    return sorted(paths), texts


def _is_test_file(path: str) -> bool:
    name = posixpath.basename(path)
    return path.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def _module_names(path: str) -> set:
    """路徑的所有 dotted 後綴（去 .py；__init__ 以套件名表示），對應 sys.path 指向任一層的匯入寫法。"""
    parts = [p for p in path[:-3].split("/") if p]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return {".".join(parts[i:]) for i in range(len(parts))}


def _parse_imports(text: str, path: str) -> set:
    """檔內匯入的 dotted 名稱（含 `from X import Y` 的 X.Y，以涵蓋匯入子模組的寫法）。"""
    mods = set()
    pkg = posixpath.dirname(path).split("/")
    for m in _PY_IMPORT.finditer(text):
        if m.group(3):
            mods.update(n for n in (i.strip().split(" as ")[0].strip() for i in m.group(3).split(",")) if n)
            continue
        src = m.group(1)
        names = [n.split(" as ")[0].strip() for n in _IMPORT_NOISE.sub("", m.group(2)).split(",")]
        if src.startswith("."):
            dots = len(src) - len(src.lstrip("."))
            rest = src.lstrip(".")
            base = pkg[: len(pkg) - (dots - 1)] if dots > 1 else pkg
            src = ".".join([*base, rest] if rest else base)
        mods.add(src)
        mods.update(f"{src}.{n}" for n in names if n and n != "*")
    return mods


def build_reverse_imports(texts: dict) -> dict:
    """{被匯入檔: {匯入它的檔}}；名稱以 dotted 後綴比對，同名多檔時全部計入（只會多選）。"""
    index = {}
    for p in texts:
        for name in _module_names(p):
            index.setdefault(name, set()).add(p)
    rev = {}
    for p, text in texts.items():
        for mod in _parse_imports(text, p):
            for dep in index.get(mod, ()):
                if dep != p:
                    rev.setdefault(dep, set()).add(p)
    return rev


def _mention_tokens(path: str, basename_counts: Counter) -> set:
    """檔名提及判準（S2b）：basename 唯一者用 basename；非唯一者要求父目錄名與 basename 同檔出現。

    非唯一時另含 (父目錄名候選, basename 候選) 二元組，兩組各須命中一個。
    """
    base = posixpath.basename(path)
    if basename_counts[base] == 1:
        stem = base.rsplit(".", 1)[0]
        return {base, stem} if "-" in stem and len(stem) > 8 else {base}  # hook 以連字號檔名經路徑載入
    parent = posixpath.basename(posixpath.dirname(path))
    return {
        f"{parent}/{base}", f'"{parent}" / "{base}"', f"'{parent}' / '{base}'",
        (frozenset({f'"{parent}"', f"'{parent}'"}), frozenset({f'"{base}"', f"'{base}'"})),
    }


def _mentions(text: str, tokens: set) -> bool:
    for t in tokens:
        hit = all(any(alt in text for alt in group) for group in t) if isinstance(t, tuple) else t in text
        if hit:
            return True
    return False


def _name_convention_tests(changed: list, paths: list) -> set:
    """S1：檔名對應（test_<stem>*.py 或 <stem>*_test.py）的測試檔。"""
    stems = {posixpath.basename(c)[:-3].replace("-", "_") for c in changed
             if c.endswith(".py") and not _is_test_file(c)} - {"__init__"}
    found = set()
    for p in filter(_is_test_file, paths):
        name = posixpath.basename(p)
        core = name[5:-3] if name.startswith("test_") else name[:-8]
        if any(core == s or core.startswith(s + "_") for s in stems):
            found.add(p)
    return found


def _direct_hits(seeds: set, deleted: list, paths: list, texts: dict, rev: dict) -> tuple:
    """S2b 第 1 層：回傳（直接匯入改動檔的檔, 以檔名提及改動檔的測試檔）。"""
    counts = Counter(posixpath.basename(p) for p in paths)
    tokens = {posixpath.basename(d) for d in deleted}
    for s in seeds:
        tokens |= _mention_tokens(s, counts)
    importers = set().union(*(rev.get(s, set()) for s in seeds)) - seeds
    mentioned = {p for p, text in texts.items()
                 if _is_test_file(p) and p not in seeds and _mentions(text, tokens)}
    return importers, mentioned


def _import_closure(frontier: set, reached: set, rev: dict, depth: Optional[int]) -> set:
    """自第 1 層的非測試匯入者往上沿匯入邊再走 depth-1 層（None 為無界），回傳新觸及的檔。"""
    found, level = set(), 1
    while frontier and (depth is None or level < depth):
        level += 1
        nxt = set().union(*(rev.get(f, set()) for f in frontier)) - reached - found
        found |= nxt
        frontier = {p for p in nxt if not _is_test_file(p)}
    return found


def select_test_files(changed_paths: list, root: str, depth: Optional[int] = TEST_SUBSET_IMPORT_DEPTH,
                      sources: Optional[tuple] = None) -> list:
    """依改動檔選出受影響的測試檔（repo 相對路徑，排序）：S2b 加上 depth 層匯入遞移。

    depth=1 等同 S2b；None 為無界。sources 可傳入 scan_sources 的結果以共用一次掃描。
    """
    if depth is not None and depth < 1:
        raise ValueError(f"depth 須 >= 1 或 None：{depth}")
    paths, texts = sources if sources is not None else scan_sources(root)
    present = set(paths)
    changed = [c for c in changed_paths if c.startswith(_SOURCE_SCAN_ROOT + "/")]
    seeds = {c for c in changed if c in present}
    deleted = [c for c in changed if c not in present]
    rev = build_reverse_imports(texts)
    importers, mentioned = _direct_hits(seeds, deleted, paths, texts, rev)
    level1 = seeds | importers | mentioned
    selected = {p for p in level1 if _is_test_file(p)} | _name_convention_tests(changed, paths)
    frontier = {p for p in importers if not _is_test_file(p)}
    selected |= {p for p in _import_closure(frontier, level1, rev, depth) if _is_test_file(p)}
    for d in {posixpath.dirname(p) for p in level1 if posixpath.basename(p) == "conftest.py"}:
        selected |= {p for p in paths if _is_test_file(p) and p.startswith(d + "/")}
    return sorted(selected)


def coupled_test_files(texts: dict, roots: tuple, modules: set) -> Optional[list]:
    """roots（目錄前綴，以 / 結尾）下直接匯入 modules（含其子模組，函式內匯入也算）的測試檔，排序。

    回 None 表示無法只靠測試檔收窄：conftest 或 tests 目錄內的共用 helper 匯入時，任何測試都可能
    經它用到該模組。產品檔匯入不算（roots 可能是整個 skill 目錄）。
    """
    prefixes = tuple(f"{m}." for m in modules)
    hits = [p for p, text in texts.items() if p.startswith(roots)
            and any(n in modules or n.startswith(prefixes) for n in _parse_imports(text, p))]
    tests = sorted(p for p in hits if _is_test_file(p))
    shared = any(posixpath.basename(p) == "conftest.py" or "tests" in p.split("/")[:-1]
                 for p in hits if not _is_test_file(p))
    return None if shared else tests


def main(argv: Optional[list] = None) -> int:
    """本機命令入口：輸入改動路徑（repo 相對），逐行輸出 select_test_files 選中的測試檔。"""
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="列出合併閘門會為這些改動路徑選中的測試檔")
    parser.add_argument("paths", nargs="+", help="改動檔（repo 相對路徑）")
    parser.add_argument("--root", default=".", help="repo 根目錄（預設當前目錄）")
    parser.add_argument("--depth", type=int, default=TEST_SUBSET_IMPORT_DEPTH, help="匯入遞移層數（預設同閘門）")
    args = parser.parse_args(argv)
    selected = select_test_files(args.paths, args.root, depth=args.depth)
    for path in selected:
        print(path)
    if not selected:
        sys.stderr.write("選中 0 個測試檔；合併閘門遇到 0 檔會退回該套件的全套件，不是免跑\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


