"""衝突與上游刪除殘留警告、orphan / reverse orphan 稽核（自 sync-claude-pull.py 純搬移）。"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from lib.sync_conflict_residue import (
    SYNC_CONFLICTS_DIR,
    detect_conflict_residue,
)
from lib.sync_exclude_manifest import (
    is_preserved as _is_preserved,
    should_exclude_on_pull as should_exclude,
)
from lib.sync_pull_preserve import (
    load_preserve_list,
)
from lib.sync_pull_merge import (
    _detect_case_only_renames,
    _find_case_variant_dirent,
    _rel_under_claude,
    clone_repo,
    compute_upstream_delta,
    find_project_root,
    print_color,
    run_git,
)
from lib.sync_pull_state import (
    is_base_reachable,
    read_base_sha,
)
from lib.sync_pull_overlay import (
    collect_remote_files,
)
from lib.sync_pull_hooks import (
    _collect_registered_hook_script_paths,
)


# detect_conflict_residue（.sync-conflicts/ 既有殘留列舉）在
# lib/sync_conflict_residue.py，本檔於頂部匯入；SessionStart 衝突殘留 hook 共用。


def warn_conflict_residue(claude_dir: Path) -> list[str]:
    """pull 開始時警告列出 .sync-conflicts/ 既有殘留（stdout 可見，不阻擋）。

    殘留代表前次 pull 衝突未走完「pull 後檢查清單」（commands/sync-pull.md），
    僅警告不中止：殘留不影響本次 pull 正確性，但需人工處理避免持續累積。

    傳回:
        list[str]: 殘留檔清單（同 detect_conflict_residue）
    """
    residue = detect_conflict_residue(claude_dir)
    if residue:
        print_color(
            f"警告: {SYNC_CONFLICTS_DIR}/ 有 {len(residue)} 個前次 pull 衝突殘留未處理:",
            "yellow",
        )
        for rel in residue:
            print_color(f"   ! {rel}")
        print_color(
            "   請依 .claude/commands/sync-pull.md「pull 後檢查清單」處理後清空",
            "yellow",
        )
    return residue


# pull 收尾的衝突標記殘留掃描（scan_conflict_marker_residue）在
# lib/sync_conflict_residue.py，本檔於頂部匯入；SessionStart hook 重用同一判準
# （tarrragon/claude#88：只掃 pull 同步範圍，非同步範圍檔案含標記字樣不計入）。


def detect_upstream_renames(temp_dir: Path, base_sha: str) -> dict[str, tuple[str, int]]:
    """base..HEAD 之間上游的改名配對，只供回報使用：{舊路徑: (新路徑, 相似度%)}。

    compute_upstream_delta 刻意以 --no-renames 套用（rename 退化為 D + A），
    此處另以 -M 取配對，讓「上游已刪除但本地已修改而保留」的提示能標明改名後繼，
    不影響任何套用行為。路徑為相對 .claude/。git 失敗時回空 dict 並寫 stderr。
    """
    try:
        result = run_git(
            ["diff", "-M", "--name-status", "--diff-filter=R", "-z", base_sha, "HEAD"],
            cwd=str(temp_dir),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        sys.stderr.write(f"[sync-pull] 改名偵測失敗，提示不含改名後繼: {exc}\n")
        return {}
    if result.returncode != 0:
        sys.stderr.write(
            f"[sync-pull] 改名偵測失敗，提示不含改名後繼: {result.stderr.strip()}\n"
        )
        return {}
    # -z 格式："R<相似度>\0<舊路徑>\0<新路徑>\0"
    fields = result.stdout.split("\0")
    renames: dict[str, tuple[str, int]] = {}
    for i in range(0, len(fields) - 2, 3):
        status, old, new = fields[i], fields[i + 1], fields[i + 2]
        if not status.startswith("R"):
            continue
        old_rel, new_rel = _rel_under_claude(old), _rel_under_claude(new)
        if old_rel is None or new_rel is None:
            continue
        similarity = int(status[1:]) if status[1:].isdigit() else 0
        renames[old_rel] = (new_rel, similarity)
    return renames


def _settings_registered_scripts(claude_dir: Path) -> set[str] | None:
    """settings.json 目前註冊的腳本路徑；讀不到或不是合法 JSON 時回 None。"""
    try:
        data = json.loads((claude_dir / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return _collect_registered_hook_script_paths(data) if isinstance(data, dict) else None


def warn_upstream_deleted_residue(
    residue: list[str],
    renames: dict[str, tuple[str, int]] | None = None,
    registered_scripts: set[str] | None = None,
) -> None:
    """pull 結尾通報「上游已刪除但本地分歧而保留」之檔（缺口 1）。

    背景：上游 delta 標記某框架檔為刪除，但本地已修改過該檔，three_way_merge_file
    保留本地（conflict=False），不進 .sync-conflicts/，pull 原本完全無通報——客製過
    框架檔後被上游刪除的孤兒於是靜默殘留。此處於 pull 結尾把這些案例列出（stdout
    可見），鏡像 warn_conflict_residue 模式。

    措辭刻意非阻擋（Premortem R1）：保留的檔可能是應清理的孤兒，也可能是
    刻意客製，腳本無法自動判別，故僅提醒不自動刪、不阻擋、不視為失敗。

    改名前身（tarrragon/claude#68）：上游其實是改名移位時，單列路徑讀起來像本地
    客製。有改名配對的檔逐行標明新路徑與相似度，舊路徑仍在 settings.json 註冊時
    一併標明（新舊兩支會同時執行）。

    參數:
        residue: apply_upstream_delta 回傳的上游已刪保留檔清單（相對 .claude/）
        renames: detect_upstream_renames 的配對；None 表示未偵測
        registered_scripts: settings.json 已註冊的腳本路徑；None 表示未知
    """
    if not residue:
        return
    renames = renames or {}
    print_color(
        f"提醒: {len(residue)} 個檔案上游已刪除，但本地版本已修改而保留:",
        "yellow",
    )
    for rel in sorted(residue):
        line = f"   ! {rel}"
        if rel in renames:
            new_rel, similarity = renames[rel]
            line += f"（上游已改名為 {new_rel}，相似度 {similarity}%）"
            if registered_scripts and rel in registered_scripts:
                line += "；settings.json 仍註冊舊路徑，新舊兩支會同時執行"
        print_color(line)
    print_color(
        "   若為應清理的孤兒請手動移除；若為刻意客製可忽略此提醒。",
        "yellow",
    )
    if any(rel in renames for rel in residue):
        print_color(
            "   標明改名者是上游改名的前身：把本地修改移到新路徑後刪除舊檔；"
            "settings.json 仍註冊舊路徑時，同時刪除該筆註冊。",
            "yellow",
        )


def compute_orphan_candidates(
    claude_dir: Path,
    upstream_dir: Path,
    preserve: set[str] | None = None,
) -> list[str]:
    """列出本地 .claude/ 有但上游 HEAD 無之檔（孤兒候選，缺口 2）。

    主動孤兒稽核：delta 路徑（base..HEAD）只看上次同步後的窗，看不到早於 base
    即已分歧的孤兒。本函式以「上游 HEAD 全檔集」對比「本地全檔集」做全量差集，
    涵蓋所有「本地有上游無」之檔（含早於 base 不在 delta 窗者）。

    過濾規則與同步主流程一致：collect_remote_files 已跳過 SKIP_DURING_SYNC 與
    symlink；再排除 preserve 清單與 should_exclude（LOCAL_ONLY / 憑證），
    避免本地特化 / runtime state 被誤列為孤兒。

    措辭刻意非阻擋（Premortem R1）：列出之檔可能是應清理的孤兒，也可能是
    刻意本地特化，腳本無法自動判別，僅供人工判斷，不自動刪、不阻擋。

    參數:
        claude_dir: 本地 .claude 目錄路徑
        upstream_dir: 上游 repo clone 路徑（其 root 對應本地 .claude/）
        preserve: sync-preserve.yaml 的 preserve 清單（相對 .claude/）

    傳回:
        list[str]: 孤兒候選相對 .claude/ 的路徑清單，已排序
    """
    if preserve is None:
        preserve = set()
    local_files = collect_remote_files(claude_dir)
    upstream_files = collect_remote_files(upstream_dir)
    orphans: list[str] = []
    for rel in local_files - upstream_files:
        rel_str = str(rel).replace("\\", "/")
        if _is_preserved(rel_str, preserve) or should_exclude(rel):
            continue
        orphans.append(rel_str)
    return sorted(orphans)


def compute_reverse_orphan_candidates(
    claude_dir: Path,
    upstream_dir: Path,
    preserve: set[str] | None = None,
) -> list[str]:
    """列出上游 HEAD 有但本地 .claude/ 無之檔（反向孤兒候選）。

    與 compute_orphan_candidates 互補：正向偵測「本地有上游無」，本函式偵測
    「上游有本地無」——即本地遺漏的上游檔案。

    過濾規則與正向一致：排除 preserve 清單與 should_exclude 範圍內的檔案，
    避免刻意不同步的檔案被誤列為遺漏。

    判準精確地只讀「集合差集」：collect_remote_files 回傳的是逐段大小寫敏感
    的相對路徑字串集合，故本函式的結論只代表「本地找不到與上游路徑逐字元
    相同的 dirent」，不代表「本地磁碟完全沒有對應內容」——上游為 SKILL.md
    而本地磁碟有 skill.md 時，兩者被視為不同元素而回傳為反向孤兒。呼叫端
    若要區分「真缺漏」與「僅大小寫不同」，須另呼叫
    _classify_reverse_orphans_by_case 對本函式的回傳結果分類，不可直接以
    此函式的回傳值等同「本地遺漏」下結論或建議操作。

    參數:
        claude_dir: 本地 .claude 目錄路徑
        upstream_dir: 上游 repo clone 路徑（其 root 對應本地 .claude/）
        preserve: sync-preserve.yaml 的 preserve 清單（相對 .claude/）

    傳回:
        list[str]: 反向孤兒候選相對 .claude/ 的路徑清單，已排序
    """
    if preserve is None:
        preserve = set()
    local_files = collect_remote_files(claude_dir)
    upstream_files = collect_remote_files(upstream_dir)
    reverse_orphans: list[str] = []
    for rel in upstream_files - local_files:
        rel_str = str(rel).replace("\\", "/")
        if _is_preserved(rel_str, preserve) or should_exclude(rel):
            continue
        reverse_orphans.append(rel_str)
    return sorted(reverse_orphans)


def _classify_reverse_orphans_by_case(
    claude_dir: Path, reverse_orphans: list[str]
) -> tuple[list[str], list[tuple[str, str]]]:
    """將反向孤兒候選依「本地是否存在僅大小寫不同的真實 dirent」分類。

    compute_reverse_orphan_candidates 的判準是逐字元集合差集（見該函式
    docstring），故候選清單裡混有兩種完全不同的情況：本地真的沒有對應內容
    （genuinely_missing），以及本地其實有內容、只是檔名大小寫與上游不同
    （case_variant_pairs）。後者若比照前者建議刪除/補齊，會把已完成的大小寫
    修復抵銷（實證見票面 Problem Analysis）。

    只用 _find_case_variant_dirent（os.scandir 讀真實 dirent）判定，不使用
    Path.exists()，與三方合併路徑的大小寫判定共用同一組工具函式。

    參數:
        claude_dir: 本地 .claude 目錄路徑
        reverse_orphans: compute_reverse_orphan_candidates 的回傳清單

    傳回:
        tuple[list[str], list[tuple[str, str]]]:
          (genuinely_missing, case_variant_pairs)
          genuinely_missing: 本地同目錄內找不到任何大小寫變體的候選（真缺漏）
          case_variant_pairs: [(上游路徑, 本地真實 dirent 相對路徑)]
    """
    genuinely_missing: list[str] = []
    case_variant_pairs: list[tuple[str, str]] = []
    for rel_str in reverse_orphans:
        rel_path = Path(rel_str)
        local_dir = claude_dir / rel_path.parent
        real_name = _find_case_variant_dirent(local_dir, rel_path.name)
        if real_name is None:
            genuinely_missing.append(rel_str)
        else:
            local_rel = str(rel_path.parent / real_name).replace("\\", "/")
            case_variant_pairs.append((rel_str, local_rel))
    return genuinely_missing, case_variant_pairs


def _print_reverse_orphans(claude_dir: Path, reverse_orphans: list[str]) -> None:
    """輸出反向孤兒結果：先依大小寫分類，真缺漏維持警示措辭，大小寫變體改述。

    真缺漏（genuinely_missing）措辭不變（見 compute_reverse_orphan_candidates
    呼叫端沿革：曾以 yellow + 「提醒」呈現，讀來像常規版本差異提示；此訊號
    字面意義是「上游有、本地此刻缺漏」，可能正是資料被非預期刪除的直接
    證據，改用 red + 「警示」不讓其被排版弱化為與新增/更新同級的例行清單
    差異）。

    大小寫變體（case_variant_pairs）不建議補齊：判準讀的是逐字元集合差集
    （見 compute_reverse_orphan_candidates docstring），對這組候選而言「本地
    缺漏」的結論本身不成立——本地確有內容，補齊會在該檔案系統上覆蓋既有的
    大小寫修復（IMP-BAL-017：措辭須複述判準實際讀的東西，不複述它想代表的
    東西）。

    參數:
        claude_dir: 本地 .claude 目錄路徑
        reverse_orphans: compute_reverse_orphan_candidates 的回傳清單
    """
    if not reverse_orphans:
        return
    genuinely_missing, case_variant_pairs = _classify_reverse_orphans_by_case(
        claude_dir, reverse_orphans
    )
    if genuinely_missing:
        print_color(  # i18n-exempt
            f"   [警示] {len(genuinely_missing)} 個上游檔案本地缺漏:", "red"
        )
        for rel in genuinely_missing:
            print_color(f"   + {rel}")
        print_color(  # i18n-exempt
            "   這些檔案存在於上游但同步後本地仍缺漏，可能為排除設定所致，"
            "亦可能為非預期刪除（如剛完成的同步過程本身刪除了它們），請立即確認。",
            "red",
        )
    if case_variant_pairs:
        print_color(  # i18n-exempt
            f"   {len(case_variant_pairs)} 個檔案僅本地與上游大小寫不一致"
            "（非缺漏，不建議補齊——若近期執行過大小寫修復，補齊會抵銷該修復）:",
            "yellow",
        )
        for upstream_rel, local_rel in case_variant_pairs:
            print_color(f"   ~ 上游: {upstream_rel}｜本地: {local_rel}")


def _list_base_files(temp_dir: Path, base_sha: str) -> set[str] | None:
    """列出 base_sha 版本下上游 repo 的全部檔案相對路徑（audit 刪除預測用）。

    base_sha 不可達（force-push / GC / partial clone 未抓到）時回傳 None。
    呼叫端必須將 None 視為「無法預測」並明示降級，不可誤用為空集合——
    空集合會使所有正向孤兒被判定為「從未存在於 base」，產生「0 個將被
    刪除」的假預覽，與本函式要修的缺陷同形。

    參數:
        temp_dir: 上游 repo clone 路徑
        base_sha: 待列出的 base commit SHA

    傳回:
        set[str] | None: base 版本下的相對路徑集合（forward slash），
        base 不可達或 ls-tree 失敗回 None
    """
    if not is_base_reachable(temp_dir, base_sha):
        return None
    result = run_git(
        ["ls-tree", "-r", "--name-only", "-z", base_sha], cwd=str(temp_dir)
    )
    if result.returncode != 0:
        return None
    return {entry for entry in result.stdout.split("\0") if entry}


def classify_orphans_by_base(
    orphans: list[str], base_files: set[str]
) -> tuple[list[str], list[str]]:
    """依正向孤兒是否曾存在於 base，分為「將被刪除」與「將保留」兩組。

    三方合併的刪除判定依 base：base 有、上游已刪、本地未改的檔案會套用
    刪除 delta。故曾存在於 base 的正向孤兒會被下次 pull 刪除；從未進入
    base 者屬本地特化，pull 不會動它。

    參數:
        orphans: compute_orphan_candidates 產出的正向孤兒相對路徑清單
        base_files: _list_base_files 產出的 base 版本相對路徑集合

    傳回:
        tuple[list[str], list[str]]: (將被刪除, 將保留)，皆已排序
    """
    will_delete = sorted(rel for rel in orphans if rel in base_files)
    will_keep = sorted(rel for rel in orphans if rel not in base_files)
    return will_delete, will_keep


def _classify_orphans_by_case(
    upstream_dir: Path, orphans: list[str]
) -> tuple[list[str], list[tuple[str, str]]]:
    """將正向孤兒候選依「上游是否存在僅大小寫不同的真實 dirent」分類。

    compute_orphan_candidates 的判準是逐字元集合差集（見該函式 docstring），
    故候選清單裡混有兩種完全不同的情況：本地檔真的不存在於上游
    （genuinely_orphan），以及上游其實有對應內容、只是檔名大小寫與本地不同
    （case_variant_pairs）。後者若比照前者建議手動移除，會刪除本地實際上與
    上游同名（僅大小寫不同）的正常檔案，屬本地內容遺失，與
    _classify_reverse_orphans_by_case 對稱（IMP-BAL-017）。

    呼叫時機要求：upstream_dir（上游 repo clone）須仍存在於磁碟——本函式以
    os.scandir 讀取真實 dirent，呼叫端不可在 clone 目錄已被清理（如
    shutil.rmtree）後才呼叫。

    只用 _find_case_variant_dirent（os.scandir 讀真實 dirent）判定，不使用
    Path.exists()，與三方合併路徑、反向孤兒分類共用同一組工具函式。

    參數:
        upstream_dir: 上游 repo clone 路徑（其 root 對應本地 .claude/），
            呼叫時必須仍存在於磁碟
        orphans: compute_orphan_candidates 的回傳清單

    傳回:
        tuple[list[str], list[tuple[str, str]]]:
          (genuinely_orphan, case_variant_pairs)
          genuinely_orphan: 上游同目錄內找不到任何大小寫變體的候選（真孤兒）
          case_variant_pairs: [(本地路徑, 上游真實 dirent 相對路徑)]
    """
    genuinely_orphan: list[str] = []
    case_variant_pairs: list[tuple[str, str]] = []
    for rel_str in orphans:
        rel_path = Path(rel_str)
        upstream_subdir = upstream_dir / rel_path.parent
        real_name = _find_case_variant_dirent(upstream_subdir, rel_path.name)
        if real_name is None:
            genuinely_orphan.append(rel_str)
        else:
            upstream_rel = str(rel_path.parent / real_name).replace("\\", "/")
            case_variant_pairs.append((rel_str, upstream_rel))
    return genuinely_orphan, case_variant_pairs


def _print_file_list(header: str, files: list[str], color: str, marker: str) -> None:
    """列印一組檔案清單：標題行 + 逐檔案帶前綴符號的明細行。

    供 _print_orphan_fallback / _print_orphan_split 共用，避免重複列印邏輯。
    """
    print_color(header, color)
    for rel in files:
        print_color(f"   {marker} {rel}")


def _print_orphan_fallback(orphans: list[str], base_sha: str | None) -> None:
    """base sha 缺失或不可達：明示無法預測刪除，降級為現行單一清單。

    禁止靜默降級——不得省略「無法預測」措辭，避免使用者誤讀為「已確認
    不會被刪除」（驗收條件之一）。
    """
    reason = (
        "base sha 缺失（sync-base.json 與舊位置 .sync-state.json 都沒有 last_synced_base_sha）"  # i18n-exempt
        if base_sha is None
        else f"base sha {base_sha} 在上游不可達"  # i18n-exempt
    )
    _print_file_list(
        f"   {len(orphans)} 個本地有上游無之檔（正向孤兒候選，"  # i18n-exempt
        f"{reason}，無法預測是否會被下次 pull 刪除）:",  # i18n-exempt
        orphans,
        "yellow",
        "!",
    )
    print_color(  # i18n-exempt
        "   沒有基準點，無法判定這些檔是否為本地特化。下次拉取走全量 overlay，"
        "未列入 sync-preserve.yaml 者，已追蹤的會轉存到 .sync-conflicts/，"
        "未追蹤的會被刪除。自建的檔請先列入 .claude/sync-preserve.yaml 再拉取；"
        "應清理的孤兒請手動移除。",
        "yellow",
    )


def _print_orphan_split(orphans: list[str], base_files: set[str]) -> None:
    """base sha 可達：依三方合併規則分「將被刪除」與「將保留」兩組列印。

    分組依據見 classify_orphans_by_base 函式實作與備註。
    """
    will_delete, will_keep = classify_orphans_by_base(orphans, base_files)
    if will_delete:
        _print_file_list(
            f"   {len(will_delete)} 個將被刪除（曾存在於 base，"  # i18n-exempt
            "下次 pull 三方合併會套用上游刪除 delta）:",  # i18n-exempt
            will_delete,
            "red",
            "!",
        )
    if will_keep:
        _print_file_list(
            f"   {len(will_keep)} 個將保留（從未存在於 base，屬本地特化）:",  # i18n-exempt
            will_keep,
            "yellow",
            "+",
        )
    print_color(  # i18n-exempt
        "   將被刪除者若非預期請於 pull 前手動處理；將保留者若為應清理的孤兒可手動移除。",
        "yellow",
    )


def _print_orphan_audit(
    upstream_dir: Path,
    orphans: list[str],
    base_sha: str | None,
    base_files: set[str] | None,
) -> None:
    """輸出正向孤兒稽核結果：先依大小寫分類，真孤兒分組措辭不變，
    大小寫變體改獨立區塊並明述不建議手動移除。

    大小寫變體判準與呈現對稱於 _print_reverse_orphans /
    _classify_reverse_orphans_by_case（見 _classify_orphans_by_case docstring，
    IMP-BAL-017）：本函式讀的是 compute_orphan_candidates 的逐字元集合差集
    結果，「孤兒」的結論對大小寫變體候選不成立——上游確有對應內容，只是
    檔名大小寫不同，若比照真孤兒建議手動移除，會刪除本地與上游同名（僅
    大小寫不同）的正常檔案。

    呼叫時機要求：upstream_dir（temp_dir clone）須仍存在於磁碟，大小寫變體
    判定需讀取其真實 dirent（見 _classify_orphans_by_case）。

    參數:
        upstream_dir: 上游 repo clone 路徑（其 root 對應本地 .claude/），
            呼叫時必須仍存在於磁碟
        orphans: 正向孤兒相對路徑清單（compute_orphan_candidates 原始輸出，
            尚未依大小寫分類）
        base_sha: 讀取自 sync-base.json 的 base commit SHA，缺失為 None
        base_files: base 版本檔案集合，base 缺失或不可達為 None
    """
    if not orphans:
        print_color("   無正向孤兒（本地 .claude/ 皆存在於上游 HEAD）", "green")  # i18n-exempt
        return
    genuinely_orphan, case_variant_pairs = _classify_orphans_by_case(
        upstream_dir, orphans
    )
    if genuinely_orphan:
        if base_files is None:
            _print_orphan_fallback(genuinely_orphan, base_sha)
        else:
            _print_orphan_split(genuinely_orphan, base_files)
    if case_variant_pairs:
        print_color(  # i18n-exempt
            f"   {len(case_variant_pairs)} 個檔案僅本地與上游大小寫不一致"
            "（非孤兒，不建議手動移除——若近期執行過大小寫修復，"
            "移除會抵銷該修復）:",
            "yellow",
        )
        for local_rel, upstream_rel in case_variant_pairs:
            print_color(f"   ~ 本地: {local_rel}｜上游: {upstream_rel}")


def detect_pending_case_renames(temp_dir: Path, base_sha: str) -> list[str]:
    """列出 base..HEAD 之間待套用的純大小寫改名，唯讀不套用（自檢用）。

    只呼叫 compute_upstream_delta + _detect_case_only_renames，不套用任何
    變更、不寫入本地檔案。回傳偵測到的新路徑（A 狀態）清單。

    涵蓋範圍（僅涵蓋此一項，非通用「同步刪除風險」全稽核）：

    涵蓋：base..upstream 之間 --no-renames 可偵測的純大小寫改名（內容不變、
    僅路徑大小寫不同的 D+A 配對）。apply_upstream_delta 已修復此路徑的套用
    邏輯，此函式回傳非空清單代表「下次 pull 會安全套用這些改名」，非「有
    刪除風險」——風險已在套用邏輯層消除，此處純粹提供變更可見度。

    不涵蓋：
      (a) cleanup_stale_files 全量 overlay 路徑的 index/disk/upstream 三方
          大小寫不一致風險（該路徑已由 _is_git_tracked 的大小寫不敏感
          fallback 機制與獨立回歸測試矩陣涵蓋，非本函式職責）；
      (b) 改名同時內容也變更的一般 rename（--no-renames 下退化為獨立
          D/A，不落在本函式「純大小寫」判定式範圍內，交由既有逐檔三方
          合併處理，不需要、也不會被本函式偵測）；
      (c) 目錄層級的大小寫改名（本函式僅比對檔案路徑字串，不展開目錄樹
          做遞迴比對）。

    參數:
        temp_dir: 上游 repo clone 路徑
        base_sha: base commit SHA

    傳回:
        list[str]: 偵測到的純大小寫改名新路徑（排序），無則為空清單
    """
    delta = compute_upstream_delta(temp_dir, base_sha)
    return sorted(_detect_case_only_renames(delta))


def run_audit() -> None:  # i18n-exempt
    """sync-pull --audit：唯讀稽核正反向孤兒候選（不動同步主流程）。

    clone 上游 → 計算正向孤兒（本地有上游無）與反向孤兒（上游有本地無）
    → 若 base sha 可達，依三方合併規則將正向孤兒分為「將被刪除」與
    「將保留」；base sha 缺失或不可達則明示無法預測刪除，降級為現行
    單一清單（不可讓空集合靜默通過造成假預覽）。另列出
    base..HEAD 之間待套用的純大小寫改名（資訊性，見
    detect_pending_case_renames 涵蓋範圍說明）。
    stdout 列出（非阻擋提醒）。不寫入任何本地檔，不更新 base SHA，純唯讀分支。
    """
    print_color("孤兒稽核：比對本地 .claude/ 與上游 HEAD...", "yellow")  # i18n-exempt
    project_root = find_project_root()
    claude_dir = project_root / ".claude"
    temp_dir = Path(tempfile.mkdtemp())
    try:
        clone_repo(temp_dir)
        preserve = load_preserve_list(claude_dir)
        orphans = compute_orphan_candidates(claude_dir, temp_dir, preserve)
        reverse_orphans = compute_reverse_orphan_candidates(
            claude_dir, temp_dir, preserve
        )
        base_sha = read_base_sha(claude_dir)
        base_files = _list_base_files(temp_dir, base_sha) if base_sha else None
        pending_renames = (
            detect_pending_case_renames(temp_dir, base_sha) if base_sha else []
        )
        # 大小寫變體分類需讀取 temp_dir 的真實 dirent（_classify_orphans_by_case），
        # 故列印須在 finally 清理 temp_dir 前完成，不可移到 try 區塊外。
        _print_orphan_audit(temp_dir, orphans, base_sha, base_files)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    if not reverse_orphans:
        print_color(  # i18n-exempt
            "   無反向孤兒（本地 .claude/ 涵蓋上游 HEAD 所有檔案）", "green"
        )
    else:
        _print_reverse_orphans(claude_dir, reverse_orphans)

    if pending_renames:
        print_color(  # i18n-exempt
            f"   {len(pending_renames)} 個待套用的純大小寫改名"
            "（下次 pull 會安全套用，資訊性列出）:",
            "yellow",
        )
        for rel in pending_renames:
            print_color(f"   ~ {rel}")
    print_color(  # i18n-exempt
        "   [自檢涵蓋範圍] 純大小寫改名項僅涵蓋 base..upstream 的路徑層純"
        "大小寫差異；不涵蓋 index/disk/upstream 三方大小寫不一致（已由"
        "_is_git_tracked fallback 涵蓋）、內容同時變更的改名、目錄層級改名。"
        "詳見 detect_pending_case_renames 文件字串。",
        "yellow",
    )
