"""Unit tests for skill_sync.cli exclude-file logic and content-hash sync comparison."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skill_sync.cli import (  # noqa: E402
    _VERSION_LINE_RE,
    _apply_prune,
    _check_push_revert,
    _check_suspect_revert,
    _diff_line_counts,
    _diverge_warning,
    _new_line_numbers_from_diff,
    _extract_python_narrative_text,
    _is_portable_declared,
    _read_sync_base,
    _record_sync_base,
    _refresh_stale_sync_base,
    _report_portability,
    _resolve_diverge_direction,
    _resolve_hook_logs_dir,
    _scan_line_for_violations,
    _skill_exists_in_publish_repo,
    _stale_version_warning,
    _write_divergence_force_log,
    _write_portability_force_log,
    _write_sync_base,
    check_portability,
    _classify_sync_status,
    _extract_local_manifest,
    _extract_single_version,
    _extract_version_string,
    _has_local_override,
    _should_exclude_file,
    build_parser,
    build_push_plan,
    cmd_list,
    cmd_pull,
    cmd_pull_all,
    cmd_push,
    compute_content_hash,
    compute_diff,
    EXCLUDE_DIRS,
    DivergedSkill,
    fetch_remote_manifest,
    get_skills_dir,
    PortabilityViolation,
    print_diff_preview,
    prune_dst_only,
    scan_push_for_banned_terms,
    SKILL_SYNC_BASE_MARKER,
    SKILL_SYNC_OVERRIDE_MARKER,
    sync_status_report,
    SyncStatus,
    update_sync_manifest,
    _warn_skill_md_case_mismatch,
)


def test_get_skills_dir_resolves_to_git_toplevel_from_repo_root(tmp_path, monkeypatch):
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, capture_output=True, check=True)
    monkeypatch.chdir(repo)

    result = get_skills_dir()

    assert result == repo / ".claude" / "skills"


def test_get_skills_dir_resolves_to_git_toplevel_from_subdirectory(tmp_path, monkeypatch):
    import subprocess

    repo = tmp_path / "repo"
    subdir = repo / ".claude" / "skills" / "skill-sync"
    subdir.mkdir(parents=True)
    subprocess.run(["git", "init"], cwd=repo, capture_output=True, check=True)
    monkeypatch.chdir(subdir)

    result = get_skills_dir()

    assert result == repo / ".claude" / "skills"


def test_get_skills_dir_falls_back_to_cwd_outside_git_repo(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    result = get_skills_dir()

    assert result == tmp_path / ".claude" / "skills"
    captured = capsys.readouterr()
    assert "Warning" in captured.err


def test_hook_logs_top_level_jsonl_excluded():
    assert _should_exclude_file(".claude/hook-logs/cli-force-usage.jsonl") is True


def test_hook_logs_nested_subdir_excluded():
    assert _should_exclude_file(".claude/hook-logs/identity-guard/usage.log") is True


def test_hook_logs_dir_registered_in_exclude_dirs():
    assert "hook-logs" in EXCLUDE_DIRS


def test_regular_skill_file_not_excluded():
    assert _should_exclude_file("SKILL.md") is False
    assert _should_exclude_file("scripts/run.py") is False


def test_existing_exclude_dirs_still_work():
    assert _should_exclude_file(".venv/lib/site-packages/foo.py") is True
    assert _should_exclude_file("__pycache__/cli.cpython-314.pyc") is True
    assert _should_exclude_file(".pytest_cache/v/cache/nodeids") is True


# 0.2.1-W3-860：EXCLUDE_DIRS 原本只排除 .pytest_cache，同類 linter/typechecker/
# coverage 產物目錄（.ruff_cache 等）缺漏，導致任何人跑過這些工具後 sync 比對
# 都會報一筆假分歧（見 ticket Problem Analysis）。
def test_ruff_cache_dir_registered_in_exclude_dirs():
    assert ".ruff_cache" in EXCLUDE_DIRS


def test_ruff_cache_file_excluded():
    assert _should_exclude_file(".ruff_cache/0.14.0/cache.bin") is True


def test_mypy_cache_dir_registered_in_exclude_dirs():
    assert ".mypy_cache" in EXCLUDE_DIRS


def test_mypy_cache_file_excluded():
    assert _should_exclude_file(".mypy_cache/3.14/module.data.json") is True


def test_htmlcov_dir_registered_in_exclude_dirs():
    assert "htmlcov" in EXCLUDE_DIRS


def test_htmlcov_file_excluded():
    assert _should_exclude_file("htmlcov/index.html") is True


# 3.4.0-W1-307.1：EXCLUDE_DIRS 拆為工具產物與政策兩個具名集合，聯集與拆分前逐項相同。
def test_exclude_dirs_split_preserves_original_members():
    import skill_sync.cli as cli_module

    original = {
        "project-integration", ".venv", "__pycache__", ".pytest_cache",
        ".ruff_cache", ".mypy_cache", "htmlcov", "build", "hook-logs",
    }
    assert cli_module.TOOL_ARTIFACT_DIRS.isdisjoint(cli_module.POLICY_EXCLUDE_DIRS)
    assert EXCLUDE_DIRS == cli_module.TOOL_ARTIFACT_DIRS | cli_module.POLICY_EXCLUDE_DIRS
    assert EXCLUDE_DIRS == original
    assert cli_module.POLICY_EXCLUDE_DIRS == {"project-integration"}


@pytest.mark.parametrize(
    "rel",
    [
        "references/project-integration/a.md",
        "build/lib/x.py",
        "foo.egg-info/PKG-INFO",
        ".egg-info/PKG-INFO",
        "hook-logs/x.log",
    ],
)
def test_exclude_dirs_split_keeps_judgment(rel):
    assert _should_exclude_file(rel) is True


# ---------- 憑證檔排除（0.2.1-W3-481：公開 repo 外洩防護） ----------

def test_credential_dotenv_excluded():
    assert _should_exclude_file(".env") is True


def test_credential_dotenv_variant_excluded():
    assert _should_exclude_file(".env.production") is True


def test_credential_secrets_yaml_excluded():
    assert _should_exclude_file("scripts/secrets.yaml") is True


def test_credential_pem_suffix_excluded():
    assert _should_exclude_file("certs/deploy.pem") is True


def test_credential_ssh_private_key_no_suffix_excluded():
    # id_rsa 等 SSH 私鑰慣例檔名無副檔名、不以 env/secret 起頭，
    # suffix/prefix 判斷標準覆蓋不到，須精確列名（PM 實測發現的附帶缺口）。
    assert _should_exclude_file("keys/id_rsa") is True


def test_credential_dotkeys_excluded():
    assert _should_exclude_file("config/.keys") is True


def test_compute_diff_excludes_credential_files_from_added(tmp_path):
    """排除必須發生在 compute_diff（--force 繞過的是互動預覽，不是 compute_diff）。"""
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    (src / "SKILL.md").write_text("hello")
    (src / ".env").write_text("TOKEN=1")
    (src / ".env.production").write_text("TOKEN=1")
    (src / "scripts").mkdir()
    (src / "scripts" / "secrets.yaml").write_text("token: abc")
    (src / "certs").mkdir()
    (src / "certs" / "deploy.pem").write_text("-----BEGIN PRIVATE KEY-----")
    (src / "keys").mkdir()
    (src / "keys" / "id_rsa").write_text("-----BEGIN OPENSSH PRIVATE KEY-----")
    (src / "config").mkdir()
    (src / "config" / ".keys").write_text("token: abc")

    diff = compute_diff(src, dst)

    assert "SKILL.md" in diff["added"]
    credential_rels = {
        ".env",
        ".env.production",
        "scripts/secrets.yaml",
        "certs/deploy.pem",
        "keys/id_rsa",
        "config/.keys",
    }
    assert not (credential_rels & set(diff["added"]))


def test_compute_diff_excludes_credential_files_from_dst_only(tmp_path):
    # dst-only 掃描也走 _should_exclude_file，憑證檔不應被列為「remote-only」
    # 而在預覽/prune 流程中被提及（見 compute_diff 的 dst 端迴圈）。
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (dst / ".env").write_text("TOKEN=1")

    diff = compute_diff(src, dst)

    assert ".env" not in diff["dst_only"]


def test_regular_skill_file_with_env_substring_not_falsely_excluded():
    # 防過度排除：檔名含 "env" 子字串但非 ".env." 前綴形態，不應被誤判
    # （前綴判斷標準要求緊接開頭的 ".env."，非任意位置的 "env" 子字串）。
    assert _should_exclude_file("scripts/environment_helper.py") is False
    assert _should_exclude_file("docs/openapi.yaml") is False


# ---------- override marker 排除（0.2.1-W3-477：傳染性缺陷防護） ----------
#
# marker 是單一 consumer 的本地宣告，不得被 push 帶上遠端——上游一旦帶有它，
# 所有 consumer pull 後該 skill 會永久落入 overridden、分歧回報全面靜默。
# compute_content_hash 已用獨立寫法排除（f.name == MARKER or ...），本組測試
# 固化 _should_exclude_file 本身也排除 marker，讓兩個消費點共用同一判定點，
# 不再各自處置（IMP-BAL-006 同一排除語意多路徑分歧的模式）。

def test_override_marker_excluded_at_skill_root():
    assert _should_exclude_file(SKILL_SYNC_OVERRIDE_MARKER) is True


def test_override_marker_excluded_nested():
    assert _should_exclude_file(f"some-skill/{SKILL_SYNC_OVERRIDE_MARKER}") is True


def test_compute_diff_excludes_override_marker_from_added(tmp_path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    (src / "SKILL.md").write_text("hello")
    (src / SKILL_SYNC_OVERRIDE_MARKER).write_text("local customization notice")

    diff = compute_diff(src, dst)

    assert "SKILL.md" in diff["added"]
    assert SKILL_SYNC_OVERRIDE_MARKER not in diff["added"]


def test_compute_diff_excludes_override_marker_from_dst_only(tmp_path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (dst / SKILL_SYNC_OVERRIDE_MARKER).write_text("local customization notice")

    diff = compute_diff(src, dst)

    assert SKILL_SYNC_OVERRIDE_MARKER not in diff["dst_only"]


# ---------- sync base marker 排除（0.2.1-W3-668：三態方向判定） ----------
#
# base 記錄檔與 override marker 同理：呼叫端本地寫入，絕不能進發佈庫或
# 影響 content hash，否則寫入 base 本身會改變 hash，造成自我循環。


def test_base_marker_excluded_at_skill_root():
    assert _should_exclude_file(SKILL_SYNC_BASE_MARKER) is True


def test_base_marker_excluded_nested():
    assert _should_exclude_file(f"some-skill/{SKILL_SYNC_BASE_MARKER}") is True


def test_compute_diff_excludes_base_marker_from_added(tmp_path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    (src / "SKILL.md").write_text("hello")
    (src / SKILL_SYNC_BASE_MARKER).write_text("0" * 64)

    diff = compute_diff(src, dst)

    assert "SKILL.md" in diff["added"]
    assert SKILL_SYNC_BASE_MARKER not in diff["added"]


def test_compute_diff_excludes_base_marker_from_dst_only(tmp_path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (dst / SKILL_SYNC_BASE_MARKER).write_text("0" * 64)

    diff = compute_diff(src, dst)

    assert SKILL_SYNC_BASE_MARKER not in diff["dst_only"]


def test_compute_diff_excludes_hook_logs_from_added(tmp_path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    (src / "SKILL.md").write_text("hello")
    hook_logs_dir = src / ".claude" / "hook-logs" / "identity-guard"
    hook_logs_dir.mkdir(parents=True)
    (hook_logs_dir / "usage.log").write_text("runtime state")
    (src / ".claude" / "hook-logs" / "cli-force-usage.jsonl").write_text("{}")

    diff = compute_diff(src, dst)

    assert "SKILL.md" in diff["added"]
    assert not any("hook-logs" in f for f in diff["added"])
    assert not any("hook-logs" in f for f in diff["modified"])
    assert not any("hook-logs" in f for f in diff["dst_only"])


def _write_skill(base: Path, name: str, version: str, body: str) -> Path:
    """建立測試用 skill 目錄，SKILL.md 含指定版本字串與內文，回傳該目錄路徑。"""
    skill_dir = base / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        f"# {name}\n\n**Version**: {version}\n\n{body}\n"
    )
    return skill_dir


def _write_skill_with_frontmatter_version(
    base: Path, name: str, version: str, body: str
) -> Path:
    """建立 SKILL.md，版本寫在 frontmatter 的 metadata.version（縮排兩格）。

    本專案實際 SKILL.md 的主流形式（多數採此寫法），與 `_write_skill` 用的
    `**Version**:` 形式不同——後者一直讓 `_extract_version_string` 的回歸
    測試綠燈，卻沒有覆蓋到真正的生產形狀，才讓 frontmatter 版本抽取的迴歸
    長期未被發現。
    """
    skill_dir = base / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\nmetadata:\n  version: {version}\n---\n\n"
        f"# {name}\n\n{body}\n"
    )
    return skill_dir


class _FakeCompletedProcess:
    """替代 subprocess.CompletedProcess，讓 update_sync_manifest 的測試不觸發真實 git/網路操作。"""

    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode
        self.stdout = ""
        self.stderr = ""


# --- compute_content_hash ---------------------------------------------------


def test_content_hash_identical_content_produces_identical_hash(tmp_path):
    a = _write_skill(tmp_path / "a", "wrap-decision", "2.5.0", "same body")
    b = _write_skill(tmp_path / "b", "wrap-decision", "2.5.0", "same body")

    assert compute_content_hash(a) == compute_content_hash(b)


def test_content_hash_different_content_produces_different_hash(tmp_path):
    a = _write_skill(tmp_path / "a", "wrap-decision", "2.5.0", "content A")
    b = _write_skill(tmp_path / "b", "wrap-decision", "2.5.0", "content B")

    assert compute_content_hash(a) != compute_content_hash(b)


def test_content_hash_ignores_mtime(tmp_path):
    skill_dir = _write_skill(tmp_path, "wrap-decision", "2.5.0", "body")
    first = compute_content_hash(skill_dir)

    (skill_dir / "SKILL.md").touch()  # 更新 mtime，不改內容

    assert compute_content_hash(skill_dir) == first


def test_content_hash_excludes_override_marker_file(tmp_path):
    skill_dir = _write_skill(tmp_path, "wrap-decision", "2.5.0", "body")
    without_marker = compute_content_hash(skill_dir)

    (skill_dir / SKILL_SYNC_OVERRIDE_MARKER).write_text("local customization notice")

    assert compute_content_hash(skill_dir) == without_marker


def test_content_hash_excludes_hook_logs_dir(tmp_path):
    skill_dir = _write_skill(tmp_path, "wrap-decision", "2.5.0", "body")
    without_logs = compute_content_hash(skill_dir)

    hook_logs = skill_dir / "hook-logs"
    hook_logs.mkdir()
    (hook_logs / "usage.log").write_text("runtime state")

    assert compute_content_hash(skill_dir) == without_logs


def test_content_hash_excludes_base_marker_file(tmp_path):
    skill_dir = _write_skill(tmp_path, "wrap-decision", "2.5.0", "body")
    without_marker = compute_content_hash(skill_dir)

    (skill_dir / SKILL_SYNC_BASE_MARKER).write_text("0" * 64)

    assert compute_content_hash(skill_dir) == without_marker


def test_content_hash_excludes_ruff_cache_dir(tmp_path):
    """acceptance 第一項：含 .ruff_cache 與不含時的內容雜湊必須相同。"""
    skill_dir = _write_skill(tmp_path, "wrap-decision", "2.5.0", "body")
    without_ruff_cache = compute_content_hash(skill_dir)

    ruff_cache = skill_dir / ".ruff_cache"
    ruff_cache.mkdir()
    (ruff_cache / "cache.bin").write_text("linter cache artifact")

    assert compute_content_hash(skill_dir) == without_ruff_cache


def test_content_hash_returns_none_for_missing_dir(tmp_path):
    assert compute_content_hash(tmp_path / "does-not-exist") is None


def test_content_hash_with_subdirectory_matches_hardcoded_digest(tmp_path):
    """含子目錄的固定 digest 斷言（0.1.0-W3-039）：rel 鍵必須是 `sub/nested.txt`
    這個 POSIX 分隔符形式，不論執行平台為何。若實作改回 `str(Path)`，在
    Windows 上會產生 `sub\\nested.txt`，鍵值改變導致雜湊與此處硬編碼值不符；
    本測試以固定內容 + 固定 digest 把這個格式鎖進斷言。"""
    skill_dir = _write_skill(tmp_path, "wrap-decision", "2.5.0", "same body")
    sub_dir = skill_dir / "sub"
    sub_dir.mkdir()
    (sub_dir / "nested.txt").write_text("nested content\n")

    expected = "f45f1ae9f5242b3a26c6709e9cbabce09078a7914d10d203d78ac605b503f976"
    assert compute_content_hash(skill_dir) == expected


# --- regression: 同號不同內容不再被判為 up_to_date（0.2.1-W3-124 §11.2） ------


def test_blog_and_publish_repo_2_5_0_same_version_different_content_are_diverged(tmp_path):
    """blog 的 2.5.0（基礎設施累積型絆腳索）與發佈庫的 2.5.0（行前預想配早期警訊）
    版本字串相同、內容不同；修改前的字串比對會誤判為 up_to_date，本測試證明
    改用內容雜湊後兩者被正確識別為分歧。"""
    local_dir = _write_skill(
        tmp_path / "local", "wrap-decision", "2.5.0",
        "基礎設施累積型絆腳索：blog 專案本地演化內容",
    )
    remote_dir = _write_skill(
        tmp_path / "remote", "wrap-decision", "2.5.0",
        "行前預想配早期警訊：發佈庫演化內容",
    )

    local_manifest = {
        "wrap-decision": {
            "version": "2.5.0",
            "hash": compute_content_hash(local_dir),
        }
    }
    remote_manifest = {
        "wrap-decision": {
            "version": "2.5.0",
            "hash": compute_content_hash(remote_dir),
        }
    }

    up_to_date, diverged, overridden, excluded, skipped, skipped_missing = (
        _classify_sync_status(local_manifest, remote_manifest, tmp_path / "local")
    )

    assert up_to_date == []
    assert overridden == []
    assert excluded == []
    assert skipped == []
    assert skipped_missing == []
    assert len(diverged) == 1
    name, local_display, remote_display = diverged[0]
    assert name == "wrap-decision"
    assert local_display == "2.5.0"
    assert remote_display == "2.5.0"


# --- _classify_sync_status ---------------------------------------------------


def test_classify_sync_status_up_to_date_when_hash_matches(tmp_path):
    local_manifest = {"foo": {"version": "1.0.0", "hash": "same-hash"}}
    remote_manifest = {"foo": {"version": "1.0.0", "hash": "same-hash"}}

    up_to_date, diverged, overridden, excluded, skipped, skipped_missing = (
        _classify_sync_status(local_manifest, remote_manifest, tmp_path)
    )

    assert up_to_date == ["foo"]
    assert diverged == []
    assert overridden == []
    assert excluded == []
    assert skipped == []
    assert skipped_missing == []


def test_classify_sync_status_skips_remote_without_hash_field(tmp_path):
    """remote 尚為舊格式（純版本字串）時不誤判為分歧或同步，改列為待更新的 skipped。"""
    local_manifest = {"foo": {"version": "1.0.0", "hash": "abc"}}
    remote_manifest = {"foo": "1.0.0"}  # 舊格式：純字串，無 hash 欄位

    up_to_date, diverged, overridden, excluded, skipped, skipped_missing = (
        _classify_sync_status(local_manifest, remote_manifest, tmp_path)
    )

    assert skipped == ["foo"]
    assert skipped_missing == []
    assert up_to_date == []
    assert diverged == []
    assert excluded == []


def test_classify_sync_status_skips_remote_missing_entirely(tmp_path):
    """remote_manifest 完全沒有此 key 時歸為 skipped_remote_missing，非 skipped_no_hash。"""
    local_manifest = {"foo": {"version": "1.0.0", "hash": "abc"}}
    remote_manifest = {}  # 該 skill 從未被記錄過

    up_to_date, diverged, overridden, excluded, skipped, skipped_missing = (
        _classify_sync_status(local_manifest, remote_manifest, tmp_path)
    )

    assert skipped_missing == ["foo"]
    assert skipped == []
    assert up_to_date == []
    assert diverged == []
    assert excluded == []


def test_classify_sync_status_respects_local_override_marker(tmp_path):
    skill_dir = tmp_path / "foo"
    skill_dir.mkdir()
    (skill_dir / SKILL_SYNC_OVERRIDE_MARKER).write_text("intentional customization")

    local_manifest = {"foo": {"version": "1.0.0", "hash": "local-hash"}}
    remote_manifest = {"foo": {"version": "2.0.0", "hash": "remote-hash"}}

    up_to_date, diverged, overridden, excluded, skipped, skipped_missing = (
        _classify_sync_status(local_manifest, remote_manifest, tmp_path)
    )

    assert overridden == ["foo"]
    assert up_to_date == []
    assert diverged == []
    assert excluded == []
    assert skipped == []
    assert skipped_missing == []


def test_classify_sync_status_excludes_by_policy(tmp_path):
    """excluded_skills 命中的名稱落入 excluded_by_policy，不落入
    skipped_remote_missing（即使 remote_manifest 完全沒有此 key，0.2.1-W3-457）。"""
    local_manifest = {"verify": {"version": "1.0.0", "hash": "abc"}}
    remote_manifest = {}  # 遠端從未記錄過此 skill

    up_to_date, diverged, overridden, excluded, skipped, skipped_missing = (
        _classify_sync_status(
            local_manifest, remote_manifest, tmp_path, excluded_skills=["verify"]
        )
    )

    assert excluded == ["verify"]
    assert skipped_missing == []
    assert up_to_date == []
    assert diverged == []
    assert overridden == []


def test_classify_sync_status_excluded_takes_priority_over_override_marker(tmp_path):
    """一個名稱不會同時落入 excluded_by_policy 與 overridden——排除政策檢查排在
    override 標記之前，即使兩個條件同時成立也只計入前者。"""
    skill_dir = tmp_path / "verify"
    skill_dir.mkdir()
    (skill_dir / SKILL_SYNC_OVERRIDE_MARKER).write_text("intentional customization")

    local_manifest = {"verify": {"version": "1.0.0", "hash": "abc"}}
    remote_manifest = {"verify": {"version": "1.0.0", "hash": "xyz"}}

    up_to_date, diverged, overridden, excluded, skipped, skipped_missing = (
        _classify_sync_status(
            local_manifest, remote_manifest, tmp_path, excluded_skills=["verify"]
        )
    )

    assert excluded == ["verify"]
    assert overridden == []


def test_classify_sync_status_excluded_skills_defaults_to_empty(tmp_path):
    """未傳 excluded_skills 時行為不變（向後相容既有呼叫端）。"""
    local_manifest = {"foo": {"version": "1.0.0", "hash": "abc"}}
    remote_manifest = {}

    up_to_date, diverged, overridden, excluded, skipped, skipped_missing = (
        _classify_sync_status(local_manifest, remote_manifest, tmp_path)
    )

    assert excluded == []
    assert skipped_missing == ["foo"]


def test_has_local_override_false_when_marker_absent(tmp_path):
    (tmp_path / "foo").mkdir()
    assert _has_local_override(tmp_path / "foo") is False


# --- sync base：三態方向判定（0.2.1-W3-668） ---------------------------------
#
# versions.json 只存 hash 與 version，本地無「上次同步到哪個 hash」的記錄；三方
# 資訊（本地／遠端／上次同步基準）塌成兩方，方向因此永遠推不出來而必須人判，
# 一次漏判即以舊版覆蓋發佈庫。本節固化：讀寫基準檔的原始行為、
# 純函式方向判定的四種組合、_classify_sync_status 向後相容（無 base 記錄時維持
# 現行 diverged 輸出）、pull/push 成功後的落盤時機。


def test_read_sync_base_returns_none_when_marker_absent(tmp_path):
    assert _read_sync_base(tmp_path) is None


def test_write_then_read_sync_base_round_trips(tmp_path):
    _write_sync_base(tmp_path, "a" * 64)
    assert _read_sync_base(tmp_path) == "a" * 64


def test_record_sync_base_writes_current_content_hash(tmp_path):
    skill_dir = _write_skill(tmp_path, "wrap-decision", "2.5.0", "body")

    _record_sync_base(skill_dir)

    assert _read_sync_base(skill_dir) == compute_content_hash(skill_dir)


def test_record_sync_base_skips_missing_dir(tmp_path):
    # compute_content_hash 回傳 None 時不應嘗試寫入不存在的目錄
    _record_sync_base(tmp_path / "does-not-exist")
    assert not (tmp_path / "does-not-exist").exists()


# --- _refresh_stale_sync_base（0.2.1-W3-1271） -------------------------------
#
# 框架正本通道（sync-claude-pull 全樹 overlay）與本地直接編輯都會讓 skill
# 內容前進而不觸碰 .skill-sync-base，之後遠端單向前進被 _resolve_diverge_direction
# 判成 conflict，報告端要求人工比對本可自動判定的情況。本節固化：只在「呼叫端已
# 確認 local == remote」且 marker 落後時才重記，並且對已正確的 marker 不做無謂寫入。


def test_refresh_stale_sync_base_rewrites_marker_when_stale(tmp_path):
    skill_dir = _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    _write_sync_base(skill_dir, "0" * 64)  # 過期 marker，代表上次同步後內容已前進

    refreshed = _refresh_stale_sync_base(tmp_path, ["demo-skill"])

    assert refreshed == 1
    assert _read_sync_base(skill_dir) == compute_content_hash(skill_dir)


def test_refresh_stale_sync_base_skips_when_marker_already_current(tmp_path):
    """marker 已等於目前雜湊：不重寫，避免報告命令對已正確的 skill 逐次觸碰檔案。"""
    skill_dir = _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    current_hash = compute_content_hash(skill_dir)
    _write_sync_base(skill_dir, current_hash)
    marker_path = skill_dir / SKILL_SYNC_BASE_MARKER
    mtime_before = marker_path.stat().st_mtime_ns

    refreshed = _refresh_stale_sync_base(tmp_path, ["demo-skill"])

    assert refreshed == 0
    assert marker_path.stat().st_mtime_ns == mtime_before


def test_refresh_stale_sync_base_skips_missing_dir(tmp_path):
    # compute_content_hash 回傳 None（目錄不存在）時略過，不視為錯誤
    assert _refresh_stale_sync_base(tmp_path, ["does-not-exist"]) == 0


def test_cmd_pull_all_refreshes_stale_marker_for_up_to_date_skill(tmp_path, monkeypatch):
    """驗收 1：marker 過期 + local == remote，跑 `skill-sync pull`（無名稱）後 marker 更新。"""
    import skill_sync.cli as cli_module

    skill_dir = _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    _write_sync_base(skill_dir, "0" * 64)  # 過期 marker（例如框架正本 overlay 通道寫入的內容）
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: tmp_path)
    _stub_manifest(
        monkeypatch, {"demo-skill": {"hash": compute_content_hash(skill_dir), "version": "1.0.0"}}
    )

    cmd_pull_all(argparse.Namespace())

    assert _read_sync_base(skill_dir) == compute_content_hash(skill_dir)


def test_cmd_pull_all_does_not_refresh_marker_for_diverged_skill(tmp_path, monkeypatch):
    """驗收 2：marker 過期 + local != remote（真分歧），跑報告後 marker 保持不變。"""
    import skill_sync.cli as cli_module

    skill_dir = _write_skill(tmp_path, "demo-skill", "1.0.0", "local body")
    _write_sync_base(skill_dir, "0" * 64)
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: tmp_path)
    _stub_manifest(monkeypatch, {"demo-skill": {"hash": "1" * 64, "version": "0.9.0"}})

    cmd_pull_all(argparse.Namespace())

    assert _read_sync_base(skill_dir) == "0" * 64


def test_cmd_pull_all_prints_refresh_count_when_markers_refreshed(tmp_path, monkeypatch, capsys):
    import skill_sync.cli as cli_module

    skill_dir = _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    _write_sync_base(skill_dir, "0" * 64)
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: tmp_path)
    _stub_manifest(
        monkeypatch, {"demo-skill": {"hash": compute_content_hash(skill_dir), "version": "1.0.0"}}
    )

    cmd_pull_all(argparse.Namespace())

    out = capsys.readouterr().out
    assert "Refreshed 1 stale" in out


def test_cmd_pull_all_silent_when_no_marker_needs_refresh(tmp_path, monkeypatch, capsys):
    """既有行為不變：marker 已正確時報告不印任何重記訊息（唯讀命令的既有安靜輸出）。"""
    import skill_sync.cli as cli_module

    skill_dir = _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    _write_sync_base(skill_dir, compute_content_hash(skill_dir))
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: tmp_path)
    _stub_manifest(
        monkeypatch, {"demo-skill": {"hash": compute_content_hash(skill_dir), "version": "1.0.0"}}
    )

    cmd_pull_all(argparse.Namespace())

    out = capsys.readouterr().out
    assert "Refreshed" not in out


# --- _resolve_diverge_direction（純函式，四種組合） ---------------------------


def test_direction_unknown_when_no_base_recorded():
    assert _resolve_diverge_direction(None, "local-hash", "remote-hash") == "unknown"


def test_direction_pull_when_local_unchanged_since_base():
    assert _resolve_diverge_direction("base", "base", "remote-moved") == "pull"


def test_direction_push_when_remote_unchanged_since_base():
    assert _resolve_diverge_direction("base", "local-moved", "base") == "push"


def test_direction_conflict_when_both_moved_since_base():
    assert _resolve_diverge_direction("base", "local-moved", "remote-moved") == "conflict"


# --- sync_status_report 整合：diverged 條目攜帶 direction ---------------------


def test_sync_status_report_diverged_direction_pull_when_local_matches_base(
    tmp_path, monkeypatch
):
    skill_dir = _write_skill(tmp_path, "demo-skill", "1.0.0", "local body")
    local_hash = compute_content_hash(skill_dir)
    _write_sync_base(skill_dir, local_hash)
    _stub_manifest(monkeypatch, {"demo-skill": {"hash": "0" * 64, "version": "0.9.0"}})

    entry = sync_status_report(tmp_path).diverged[0]

    assert entry.direction == "pull"


def test_sync_status_report_diverged_direction_push_when_remote_matches_base(
    tmp_path, monkeypatch
):
    skill_dir = _write_skill(tmp_path, "demo-skill", "1.0.0", "local body")
    remote_hash = "0" * 64
    _write_sync_base(skill_dir, remote_hash)
    _stub_manifest(monkeypatch, {"demo-skill": {"hash": remote_hash, "version": "0.9.0"}})

    entry = sync_status_report(tmp_path).diverged[0]

    assert entry.direction == "push"


def test_sync_status_report_diverged_direction_conflict_when_both_moved(
    tmp_path, monkeypatch
):
    skill_dir = _write_skill(tmp_path, "demo-skill", "1.0.0", "local body")
    _write_sync_base(skill_dir, "b" * 64)
    _stub_manifest(monkeypatch, {"demo-skill": {"hash": "0" * 64, "version": "0.9.0"}})

    entry = sync_status_report(tmp_path).diverged[0]

    assert entry.direction == "conflict"


def test_sync_status_report_diverged_direction_unknown_when_no_base_backward_compat(
    tmp_path, monkeypatch
):
    """既有 skill（從未走過 pull/push 記錄 base）維持現行 diverged 輸出：
    local/remote/pull_command/push_command 不變，direction 落回 "unknown"。"""
    _write_skill(tmp_path, "demo-skill", "1.0.0", "local body")
    _stub_manifest(monkeypatch, {"demo-skill": {"hash": "0" * 64, "version": "0.9.0"}})

    entry = sync_status_report(tmp_path).diverged[0]

    assert entry.direction == "unknown"
    assert entry.pull_command == "skill-sync pull demo-skill"
    assert entry.push_command == "skill-sync push demo-skill"


def test_diverged_skill_fields_include_direction_with_default():
    """direction 有預設值，既有只帶前五個欄位的建構呼叫仍合法。"""
    entry = DivergedSkill(
        name="foo", local="1.0", remote="2.0",
        pull_command="skill-sync pull foo", push_command="skill-sync push foo",
    )
    assert entry.direction == "unknown"


# --- _extract_local_manifest -------------------------------------------------


def test_extract_local_manifest_builds_hash_and_version(tmp_path):
    skills_dir = tmp_path / "skills"
    skill_dir = _write_skill(skills_dir, "wrap-decision", "2.7.0", "body")

    manifest = _extract_local_manifest(skills_dir)

    assert manifest["wrap-decision"]["version"] == "2.7.0"
    assert manifest["wrap-decision"]["hash"] == compute_content_hash(skill_dir)


def test_extract_local_manifest_empty_dir_returns_empty(tmp_path):
    assert _extract_local_manifest(tmp_path / "no-such-dir") == {}


# --- _warn_skill_md_case_mismatch（0.2.1-W3-370） ----------------------------


def test_warn_case_mismatch_emits_warning_for_lowercase_variant(tmp_path, capsys):
    skills_dir = tmp_path / "skills"
    skill_dir = skills_dir / "error-pattern"
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.md").write_text("# error-pattern\n")

    _warn_skill_md_case_mismatch(skills_dir)

    captured = capsys.readouterr()
    assert "error-pattern" in captured.err
    assert "skill.md" in captured.err


def test_warn_case_mismatch_silent_for_correct_uppercase(tmp_path, capsys):
    skills_dir = tmp_path / "skills"
    _write_skill(skills_dir, "wrap-decision", "2.7.0", "body")

    _warn_skill_md_case_mismatch(skills_dir)

    captured = capsys.readouterr()
    assert captured.err == ""


def test_warn_case_mismatch_missing_base_dir_no_error(tmp_path):
    _warn_skill_md_case_mismatch(tmp_path / "no-such-dir")


# --- prune_dst_only（--prune 刪除傳播，0.2.1-W3-350） ------------------------
#
# push 對 remote-only 檔案的預設是保留（避免誤刪上游內容），代價是本地的刪除與
# 更名永遠傳不到遠端，殘留檔會被其他 consumer 專案 pull 下去。--prune 是顯式
# opt-in 的刪除路徑，預設行為不變。


def test_prune_deletes_dst_only_files(tmp_path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (src / "SKILL.md").write_text("kept")
    (dst / "SKILL.md").write_text("kept")
    (dst / "obsolete-hook.py").write_text("removed locally")

    diff = compute_diff(src, dst)
    removed = prune_dst_only(dst, diff)

    assert removed == 1
    assert not (dst / "obsolete-hook.py").exists()
    assert (dst / "SKILL.md").exists()


def test_prune_removes_directories_left_empty(tmp_path):
    """刪光某目錄下所有檔案後該目錄應一併消失，否則遠端留下空殼目錄。"""
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    (src / "SKILL.md").write_text("kept")
    hooks = dst / "hooks"
    hooks.mkdir(parents=True)
    (dst / "SKILL.md").write_text("kept")
    (hooks / "old-a.py").write_text("gone")
    (hooks / "old-b.py").write_text("gone")

    diff = compute_diff(src, dst)
    prune_dst_only(dst, diff)

    assert not hooks.exists()


def test_prune_leaves_excluded_dirs_untouched(tmp_path):
    """project-integration 等排除目錄不進 dst_only，故 prune 不得波及。"""
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (src / "SKILL.md").write_text("kept")
    (dst / "SKILL.md").write_text("kept")
    (dst / "obsolete-hook.py").write_text("removed locally")
    integration = dst / "project-integration"
    integration.mkdir(parents=True)
    (integration / "triggers.md").write_text("consumer-specific")

    diff = compute_diff(src, dst)
    removed = prune_dst_only(dst, diff)

    # removed > 0 使空目錄清理實際執行，確認該掃描不會波及排除目錄
    assert removed == 1
    assert (integration / "triggers.md").exists()


def test_prune_returns_zero_when_no_dst_only(tmp_path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (src / "SKILL.md").write_text("same")
    (dst / "SKILL.md").write_text("same")

    diff = compute_diff(src, dst)

    assert prune_dst_only(dst, diff) == 0


def test_prune_leaves_already_empty_excluded_dir_untouched(tmp_path):
    """空的排除目錄（非本次 prune 清空）不應被空目錄清理波及（0.2.1-W3-354）。

    SKILL.md 對外宣稱 project-integration/ 對 --prune 不可及；先前的空目錄清理是
    對 dst 底下所有目錄無差別掃描，未套用 _should_exclude_file，故本已為空的
    project-integration/ 仍會被判定為「清空後留下的空殼」而 rmdir。
    """
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (src / "SKILL.md").write_text("kept")
    (dst / "SKILL.md").write_text("kept")
    (dst / "obsolete-hook.py").write_text("removed locally")
    integration = dst / "project-integration"
    integration.mkdir(parents=True)

    diff = compute_diff(src, dst)
    removed = prune_dst_only(dst, diff)

    assert removed == 1
    assert integration.exists()


def test_prune_survives_symlink_pointing_to_directory(tmp_path):
    """指向目錄的 symlink 不得中斷 push（0.2.1-W3-354）。

    空目錄清理對 dst 底下所有目錄無差別掃描（含 is_dir() 為 True 的
    symlink-to-dir）；對這類 symlink 呼叫 rmdir() 在 POSIX 上拋
    NotADirectoryError，未被捕捉時會在 overlay_copy 已改動暫存 clone 之後
    中斷 push。
    """
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (src / "SKILL.md").write_text("kept")
    (dst / "SKILL.md").write_text("kept")
    (dst / "obsolete-hook.py").write_text("removed locally")

    real_target = tmp_path / "outside-empty-dir"
    real_target.mkdir()
    (dst / "linked-dir").symlink_to(real_target, target_is_directory=True)

    diff = compute_diff(src, dst)

    removed = prune_dst_only(dst, diff)  # 不應拋例外

    assert removed == 1


def test_build_push_plan_marks_dst_only_prunable_when_enabled():
    """cmd_push 的 diff+prune 收斂為單一 plan：prunable 欄位取代獨立的 prune 旗標。"""
    diff = {"added": [], "modified": [], "unchanged": [], "dst_only": ["a.py", "b.py"]}

    plan_enabled = build_push_plan(diff, prune=True)
    plan_disabled = build_push_plan(diff, prune=False)

    assert plan_enabled["prunable"] == ["a.py", "b.py"]
    assert plan_disabled["prunable"] == []
    assert plan_enabled["dst_only"] == ["a.py", "b.py"]


def test_apply_prune_warns_on_count_mismatch(tmp_path, capsys, monkeypatch):
    """印出的刪除數與預覽承諾數不一致時要有訊號（0.2.1-W3-354）。"""
    import skill_sync.cli as cli_module

    monkeypatch.setattr(cli_module, "prune_dst_only", lambda dst, diff: 0)
    plan = {"dst_only": ["a.py"], "prunable": ["a.py"]}

    _apply_prune(tmp_path, plan)

    err = capsys.readouterr().err
    assert "WARNING" in err


def test_apply_prune_silent_when_count_matches(tmp_path, capsys, monkeypatch):
    import skill_sync.cli as cli_module

    monkeypatch.setattr(cli_module, "prune_dst_only", lambda dst, diff: 1)
    plan = {"dst_only": ["a.py"], "prunable": ["a.py"]}

    _apply_prune(tmp_path, plan)

    err = capsys.readouterr().err
    assert "WARNING" not in err


# --- cmd_push（0.2.1-W3-355：先前零覆蓋，變異測試證實移除 prunable guard 後 27
# 個測試仍全綠）-----------------------------------------------------------------
#
# 隔離策略：run_git 與 subprocess.run 皆改記錄呼叫、不觸網；tempfile.TemporaryDirectory
# 換成指向測試自建的固定目錄，事先在其中放好「clone 後」應有的遠端內容，因為 clone
# 本身被 no-op 掉，程式碼看到的仍是同一個 target 目錄。update_sync_manifest 另有專屬
# 測試覆蓋，此處只 no-op 避免它自己的 git 呼叫混進斷言。


class _RecordingArgs:
    def __init__(self, name, prune, force, message=None):
        self.name = name
        self.prune = prune
        self.force = force
        self.message = message


def _stub_git_recording(monkeypatch):
    """記錄每次 run_git 呼叫的子命令與 subprocess.run 呼叫，回傳 (git_calls, diff_calls)。"""
    import skill_sync.cli as cli_module

    git_calls: list[list[str]] = []
    diff_calls: list[None] = []

    def _fake_run_git(args, cwd=None):
        git_calls.append(args)
        return _FakeCompletedProcess(returncode=0)

    def _fake_subprocess_run(*a, **k):
        diff_calls.append(None)
        return _FakeCompletedProcess(returncode=1)  # 有 staged 變更

    monkeypatch.setattr(cli_module, "run_git", _fake_run_git)
    monkeypatch.setattr(cli_module.subprocess, "run", _fake_subprocess_run)
    monkeypatch.setattr(cli_module, "update_sync_manifest", lambda tmp: None)
    return git_calls, diff_calls


def _stub_fixed_tempdir(monkeypatch, scratch_dir: Path) -> None:
    """讓 cmd_push 的 `with tempfile.TemporaryDirectory()` 落在測試預先佈置好的固定目錄。"""
    import contextlib

    import skill_sync.cli as cli_module

    @contextlib.contextmanager
    def _fixed():
        yield str(scratch_dir)

    monkeypatch.setattr(cli_module.tempfile, "TemporaryDirectory", _fixed)


def test_cmd_push_prune_only_deletion_still_commits(tmp_path, monkeypatch):
    """僅有刪除（無 added/modified）時，--prune 仍必須提交，不得回報「無變更」。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    (skills_dir / "demo-skill").mkdir(parents=True)
    (skills_dir / "demo-skill" / "SKILL.md").write_text("kept")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("kept")
    (remote_skill / "obsolete.py").write_text("removed locally")
    _stub_fixed_tempdir(monkeypatch, scratch)

    git_calls, _ = _stub_git_recording(monkeypatch)

    args = _RecordingArgs(name="demo-skill", prune=True, force=True)
    cmd_push(args)

    assert not (remote_skill / "obsolete.py").exists()
    assert ["commit", "-m", "Update skill: demo-skill"] in git_calls
    assert ["push"] in git_calls


def test_cmd_push_force_still_excludes_credential_files(tmp_path, monkeypatch):
    """--force 只跳過互動預覽的 [y/N] 確認，不得繞過 compute_diff 的排除判斷標準

    （0.2.1-W3-481 acceptance 2：排除必須發生在 compute_diff，overlay_copy
    只複製 diff["added"] + diff["modified"]，憑證檔不進 added 就不會被複製
    進暫存 clone、也就不會被後續 `git add -A` 帶上）。
    """
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    (skills_dir / "demo-skill").mkdir(parents=True)
    (skills_dir / "demo-skill" / "SKILL.md").write_text("kept")
    (skills_dir / "demo-skill" / ".env").write_text("TOKEN=leaked-if-not-excluded")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("outdated")
    _stub_fixed_tempdir(monkeypatch, scratch)

    git_calls, _ = _stub_git_recording(monkeypatch)

    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    assert not (remote_skill / ".env").exists()
    assert ["commit", "-m", "Update skill: demo-skill"] in git_calls
    assert ["push"] in git_calls


def test_cmd_push_never_pushes_override_marker(tmp_path, monkeypatch):
    """0.2.1-W3-477：marker 是單一 consumer 的本地宣告，push 絕不能把它帶上遠端

    ——上游一旦帶有 marker，所有 consumer pull 後該 skill 會永久落入
    overridden、分歧回報全面靜默（單一本地宣告變成全體的靜默開關）。
    """
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    (skills_dir / "demo-skill").mkdir(parents=True)
    (skills_dir / "demo-skill" / "SKILL.md").write_text("kept")
    (skills_dir / "demo-skill" / SKILL_SYNC_OVERRIDE_MARKER).write_text(
        "local customization notice"
    )
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("outdated")
    _stub_fixed_tempdir(monkeypatch, scratch)

    git_calls, _ = _stub_git_recording(monkeypatch)

    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    assert not (remote_skill / SKILL_SYNC_OVERRIDE_MARKER).exists()
    assert ["commit", "-m", "Update skill: demo-skill"] in git_calls
    assert ["push"] in git_calls


def test_cmd_push_without_force_rejects_and_skips_deletion(tmp_path, monkeypatch):
    """非 force 模式下使用者拒絕確認時，不得刪除也不得提交。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    (skills_dir / "demo-skill").mkdir(parents=True)
    (skills_dir / "demo-skill" / "SKILL.md").write_text("kept")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("kept")
    (remote_skill / "obsolete.py").write_text("removed locally")
    _stub_fixed_tempdir(monkeypatch, scratch)

    git_calls, _ = _stub_git_recording(monkeypatch)
    monkeypatch.setattr("builtins.input", lambda *_: "n")

    args = _RecordingArgs(name="demo-skill", prune=True, force=False)
    with pytest.raises(SystemExit) as exc:
        cmd_push(args)

    assert exc.value.code != 0
    assert (remote_skill / "obsolete.py").exists()
    assert not any(call and call[0] == "commit" for call in git_calls)
    assert not any(call and call[0] == "push" for call in git_calls)


def test_cmd_push_records_sync_base_after_successful_push(tmp_path, monkeypatch):
    """完整 push（有變更、有 commit/push）成功後，local 端須留下這次的發佈庫
    hash，供下次同步的三態判定使用（0.2.1-W3-668）。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    (skills_dir / "demo-skill").mkdir(parents=True)
    (skills_dir / "demo-skill" / "SKILL.md").write_text("kept")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("outdated")
    _stub_fixed_tempdir(monkeypatch, scratch)

    _stub_git_recording(monkeypatch)

    source = skills_dir / "demo-skill"
    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    assert _read_sync_base(source) == compute_content_hash(source)


def test_cmd_push_records_sync_base_on_no_changes_fast_path(tmp_path, monkeypatch):
    """diff/prunable 皆空的快速返回路徑（已知 local 與 remote 一致）也要記錄 base，
    否則這個 skill 永遠停在無 base 記錄、退化為現行 diverged 輸出。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    (skills_dir / "demo-skill").mkdir(parents=True)
    (skills_dir / "demo-skill" / "SKILL.md").write_text("same")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("same")
    _stub_fixed_tempdir(monkeypatch, scratch)
    monkeypatch.setattr(
        cli_module, "run_git", lambda args, cwd=None: _FakeCompletedProcess(returncode=0)
    )

    source = skills_dir / "demo-skill"
    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    assert _read_sync_base(source) == compute_content_hash(source)


def test_cmd_push_clone_disables_autocrlf(tmp_path, monkeypatch):
    """push 用的暫存 clone 若繼承 Git for Windows 系統層 core.autocrlf=true，
    checkout 出來的內容會變成 CRLF，使雜湊與本地不同（0.1.0-W3-039）。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    (skills_dir / "demo-skill").mkdir(parents=True)
    (skills_dir / "demo-skill" / "SKILL.md").write_text("kept")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("kept")
    _stub_fixed_tempdir(monkeypatch, scratch)

    git_calls, _ = _stub_git_recording(monkeypatch)

    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    clone_calls = [call for call in git_calls if "clone" in call]
    assert clone_calls, "expected at least one clone call"
    assert all(call[:2] == ["-c", "core.autocrlf=false"] for call in clone_calls)


def test_cmd_push_clones_publish_repo_exactly_once(tmp_path, monkeypatch):
    """一次 push 對發佈庫只 clone 一次（0.2.1-W3-1300）。

    可攜性閘門要判斷「這個 skill 是否已收錄於發佈庫的 versions.json」，該事實
    先前經 fetch_remote_manifest 自己 clone 一次取得，而 push 本體隨後又 clone
    一次做 diff 與推送——同一份遠端內容取兩次。本測試把兩個取得管道都算進來：
    run_git（push 本體）與 subprocess.run（fetch_remote_manifest 自己發的
    clone），只要 argv 含 "clone" 就計數，避免修正後把 clone 從一個管道搬到另一
    個管道仍算通過。

    以「有違規但未宣告 portable」的 skill 佈題：這是閘門唯一會去查遠端的分支，
    也是實務上最常走到的分支（框架專屬 skill 談 .claude/ 路徑是正當內容）。

    另佈置合法 `.skill-sync-base` marker，讓 _check_push_revert 的完整歷史
    clone 不觸發：那是另一個問題的另一次查詢（比對本地內容 vs 發佈庫歷史，
    需要不設 --depth 的完整歷史），與本票要消除的「同一份 versions.json 取
    兩次」在資料需求上不同源，無法併入 push 本體的 depth-1 clone，屬
    0.2.1-W3-1302 / 1303 的範圍。
    """
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    skill = _write_portable_skill(
        skills_dir,
        "demo",
        PLAIN_FRONTMATTER + "\nSee `.claude/pm-rules/tdd-flow.md`.\n",
    )
    (skill / cli_module.SKILL_SYNC_BASE_MARKER).write_text("base-hash\n")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    repo = scratch / "repo"
    (repo / "demo").mkdir(parents=True)
    (repo / "demo" / "SKILL.md").write_text("remote")
    (repo / "versions.json").write_text(json.dumps({"demo": {"hash": "abc"}}))
    _stub_fixed_tempdir(monkeypatch, scratch)

    git_calls, _ = _stub_git_recording(monkeypatch)

    subprocess_argv: list[list[str]] = []

    def _recording_subprocess_run(*args, **kwargs):
        argv = list(args[0]) if args else []
        subprocess_argv.append(argv)
        return _FakeCompletedProcess(returncode=1)  # 有 staged 變更

    monkeypatch.setattr(cli_module.subprocess, "run", _recording_subprocess_run)

    cmd_push(_RecordingArgs(name="demo", prune=False, force=True))

    clone_calls = [call for call in git_calls if "clone" in call]
    clone_calls += [argv for argv in subprocess_argv if "clone" in argv]
    assert len(clone_calls) == 1, f"expected exactly one clone, got {clone_calls}"


# --- cmd_pull 記錄 sync base（0.2.1-W3-668） ----------------------------------


def _stub_git_noop(monkeypatch):
    """cmd_pull 只需 run_git 不觸網，不像 cmd_push 需要記錄呼叫序列或 subprocess.run。"""
    import skill_sync.cli as cli_module

    monkeypatch.setattr(
        cli_module, "run_git", lambda args, cwd=None: _FakeCompletedProcess(returncode=0)
    )


def test_cmd_pull_records_sync_base_after_applying_changes(tmp_path, monkeypatch):
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("fresh remote content")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_noop(monkeypatch)

    args = argparse.Namespace(name="demo-skill", force=True)
    cmd_pull(args)

    target = skills_dir / "demo-skill"
    assert _read_sync_base(target) == compute_content_hash(target)
    assert _read_sync_base(target) == compute_content_hash(remote_skill)


def test_cmd_pull_records_sync_base_when_already_up_to_date(tmp_path, monkeypatch):
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    target = skills_dir / "demo-skill"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("same content")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("same content")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_noop(monkeypatch)

    args = argparse.Namespace(name="demo-skill", force=True)
    cmd_pull(args)

    assert _read_sync_base(target) == compute_content_hash(target)


def test_cmd_pull_clone_disables_autocrlf(tmp_path, monkeypatch):
    """pull 用的暫存 clone 同樣需要 -c core.autocrlf=false（0.1.0-W3-039）。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("fresh remote content")
    _stub_fixed_tempdir(monkeypatch, scratch)

    git_calls: list[list[str]] = []

    def _fake_run_git(args, cwd=None):
        git_calls.append(args)
        return _FakeCompletedProcess(returncode=0)

    monkeypatch.setattr(cli_module, "run_git", _fake_run_git)

    args = argparse.Namespace(name="demo-skill", force=True)
    cmd_pull(args)

    clone_calls = [call for call in git_calls if "clone" in call]
    assert clone_calls, "expected at least one clone call"
    assert all(call[:2] == ["-c", "core.autocrlf=false"] for call in clone_calls)


# --- cmd_list（0.1.0-W3-039：clone 呼叫需帶 -c core.autocrlf=false） ----------


def test_cmd_list_clone_disables_autocrlf(monkeypatch):
    """list 用的暫存 clone 同樣需要 -c core.autocrlf=false（0.1.0-W3-039）。"""
    import skill_sync.cli as cli_module

    git_calls: list[list[str]] = []

    def _fake_run_git(args, cwd=None):
        git_calls.append(args)
        return _FakeCompletedProcess(returncode=0)

    monkeypatch.setattr(cli_module, "run_git", _fake_run_git)

    cmd_list(argparse.Namespace())

    clone_calls = [call for call in git_calls if "clone" in call]
    assert clone_calls, "expected at least one clone call"
    assert all(call[:2] == ["-c", "core.autocrlf=false"] for call in clone_calls)


# --- cmd_pull_all 依 direction 分組列印（0.2.1-W3-668） -----------------------


def test_cmd_pull_all_groups_diverged_entries_by_direction(monkeypatch, capsys):
    import skill_sync.cli as cli_module

    def _entry(name: str, direction: str) -> DivergedSkill:
        return DivergedSkill(
            name=name, local=f"local-{name}", remote=f"remote-{name}",
            pull_command=f"skill-sync pull {name}",
            push_command=f"skill-sync push {name}",
            direction=direction,
        )

    status = SyncStatus(
        repo_url="https://example.com/repo.git",
        remote_count=4,
        up_to_date=[],
        diverged=[
            _entry("a", "pull"),
            _entry("b", "push"),
            _entry("c", "conflict"),
            _entry("d", "unknown"),
        ],
        overridden=[],
        excluded_by_policy=[],
        skipped_no_hash=[],
        skipped_remote_missing=[],
    )
    monkeypatch.setattr(cli_module, "sync_status_report", lambda skills_dir: status)
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: Path("/does-not-matter"))

    cmd_pull_all(argparse.Namespace())

    out = capsys.readouterr().out
    assert "[SHOULD PULL]" in out and "skill-sync pull a" in out
    assert "[SHOULD PUSH]" in out and "skill-sync push b" in out
    assert "[CONFLICT]" in out
    assert "skill-sync pull c" in out and "skill-sync push c" in out
    assert "[DIVERGED]" in out
    assert "skill-sync pull d" in out and "skill-sync push d" in out


def test_push_parser_accepts_prune_flag():
    """--prune 必須是 push 的合法旗標，且預設關閉（安全預設不因新增旗標改變）。"""
    parser = build_parser()

    with_prune = parser.parse_args(["push", "demo-skill", "--prune"])
    without_prune = parser.parse_args(["push", "demo-skill"])

    assert with_prune.prune is True
    assert without_prune.prune is False


def test_pull_parser_has_no_prune_flag():
    """prune 僅適用 push 方向；pull 誤帶會刪本地檔案，故不提供此旗標。"""
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(["pull", "demo-skill", "--prune"])


def test_pull_help_does_not_claim_no_name_form_updates_all_installed(capsys):
    """0.2.1-W3-1284：無名稱形式自 W3-124 起即為純報告（無 input() 提示、
    無 overlay_copy），`--help` 不得再宣稱它會 update all installed —— 另一
    consumer 曾依這句文字誤判該命令為寫入命令。"""
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(["pull", "--help"])

    out = capsys.readouterr().out
    assert "update all installed" not in out
    assert "report" in out.lower()
    assert "sync_status" not in out.lower()  # 面向使用者文字，不外洩內部函式名


# --- sync_status_report（對外契約，0.2.1-W3-353） ----------------------------
#
# 此函式是 skill-sync 對消費端的公開介面。先前消費端（sync-claude-push）取用
# 底線私有名並自行重寫取檔與來源設定，造成兩端對同一批 skill 比對不同 repo。
# 這組測試釘住的是「單一入口涵蓋 repo 解析 + 取檔 + 分類」這個契約本身。


def test_public_contract_names_exist_for_consumers(tmp_path, monkeypatch):
    """契約斷言放在 skill-sync 自身套件內：改名這些名稱時 skill 側測試也必須轉紅。

    先前這組名稱只在 consumer 側（sync-claude-push 測試）被斷言存在；依 W3-350
    的驗收工作流改名私有函式時，skill 側全綠、consumer 側才靜默降級（0.2.1-W3-355）。
    """
    assert hasattr(sync_status_report, "__call__")
    assert SyncStatus._fields == (
        "repo_url",
        "remote_count",
        "up_to_date",
        "diverged",
        "overridden",
        "excluded_by_policy",
        "skipped_no_hash",
        "skipped_remote_missing",
    )
    assert DivergedSkill._fields == (
        "name",
        "local",
        "remote",
        "pull_command",
        "push_command",
        "direction",
        "suspect_revert_commit",
        "push_prune_command",
    )


def _stub_manifest(monkeypatch, payload):
    """替換取檔層，讓分類測試不觸網。"""
    import skill_sync.cli as cli_module

    monkeypatch.setattr(cli_module, "fetch_remote_manifest", lambda url: payload)


def test_sync_status_report_resolves_repo_url_from_environment(tmp_path, monkeypatch):
    """repo 來源必須走 get_repo_url，消費端才不會各自硬編出第二個來源。"""
    monkeypatch.setenv("SKILL_SYNC_REPO", "https://github.com/example/other.git")
    _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    _stub_manifest(monkeypatch, {})

    status = sync_status_report(tmp_path)

    assert status.repo_url == "https://github.com/example/other.git"


def test_sync_status_report_classifies_matching_hash_as_up_to_date(tmp_path, monkeypatch):
    skill_dir = _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    _stub_manifest(
        monkeypatch,
        {"demo-skill": {"hash": compute_content_hash(skill_dir), "version": "1.0.0"}},
    )

    status = sync_status_report(tmp_path)

    assert status.up_to_date == ["demo-skill"]
    assert status.diverged == []


def test_sync_status_report_carries_remediation_commands_per_skill(tmp_path, monkeypatch):
    """分歧項目自帶命令字串，消費端不需要（也不該）自己拼一份指引。"""
    _write_skill(tmp_path, "demo-skill", "1.0.0", "local body")
    _stub_manifest(monkeypatch, {"demo-skill": {"hash": "0" * 64, "version": "0.9.0"}})

    entry = sync_status_report(tmp_path).diverged[0]

    assert entry.pull_command == "skill-sync pull demo-skill"
    assert entry.push_command == "skill-sync push demo-skill"


def test_remediation_commands_are_accepted_by_the_parser(tmp_path, monkeypatch):
    """命令字串由本模組產出，仍須能被自己的 parser 接受，否則指引再次成為死字串。"""
    _write_skill(tmp_path, "demo-skill", "1.0.0", "local body")
    _stub_manifest(monkeypatch, {"demo-skill": {"hash": "0" * 64, "version": "0.9.0"}})
    parser = build_parser()

    entry = sync_status_report(tmp_path).diverged[0]

    for command in (entry.pull_command, entry.push_command):
        tokens = command.split()
        assert tokens[0] == "skill-sync"
        parser.parse_args(tokens[1:])


def test_sync_status_report_rejects_non_mapping_manifest(tmp_path, monkeypatch):
    """遠端回 list/None 時給出可辨識的錯誤，而非讓 .get 在下游炸成 AttributeError。"""
    _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    _stub_manifest(monkeypatch, ["not", "a", "mapping"])

    with pytest.raises(ValueError, match="versions.json"):
        sync_status_report(tmp_path)


def test_sync_status_report_reports_empty_remote_as_zero_entries(tmp_path, monkeypatch):
    """遠端回空 dict 不得讀起來像檢查通過——remote_count 讓消費端能分辨。"""
    _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    _stub_manifest(monkeypatch, {})

    status = sync_status_report(tmp_path)

    assert status.remote_count == 0
    assert status.skipped_remote_missing == ["demo-skill"]


def test_sync_status_report_passes_excluded_skills_through(tmp_path, monkeypatch):
    """excluded_skills 由公開入口原樣傳給分類器，落入 excluded_by_policy 而非
    skipped_remote_missing（0.2.1-W3-457：呼叫端注入排除政策）。"""
    _write_skill(tmp_path, "verify", "1.0.0", "body")
    _stub_manifest(monkeypatch, {})

    status = sync_status_report(tmp_path, excluded_skills=["verify"])

    assert status.excluded_by_policy == ["verify"]
    assert status.skipped_remote_missing == []


def test_sync_status_report_handles_missing_skills_dir(tmp_path, monkeypatch):
    _stub_manifest(monkeypatch, {})

    status = sync_status_report(tmp_path / "absent")

    assert status.up_to_date == []
    assert status.skipped_no_hash == []
    assert status.skipped_remote_missing == []


def _init_bare_repo_with_versions_json(tmp_path: Path, payload: dict | None) -> Path:
    """建一個本地 bare git repo，選擇性在根目錄放一份 versions.json 並 commit。

    `fetch_remote_manifest` 改走 git clone 後，測試不再需要真的連網——本地
    bare repo 的 `git clone` 走一模一樣的程式碼路徑（clone / sparse-checkout /
    讀檔），只是 transport 換成檔案系統，行為與對真實 GitHub repo 完全等價。
    `payload=None` 時建一個沒有 versions.json 的 repo，用於驗證「根目錄無此
    檔案」分支。
    """
    import subprocess as sp

    bare = tmp_path / "bare.git"
    sp.run(["git", "init", "--bare", "-q", str(bare)], check=True)
    # HEAD 明確指向 main，不依賴 init.defaultBranch 設定——clone 沒指定分支時
    # 一律解析 HEAD，HEAD 若指向一個從未被推送過的分支，clone 會失敗。
    sp.run(["git", "-C", str(bare), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)

    seed = tmp_path / "seed"
    sp.run(["git", "init", "-q", str(seed)], check=True)
    sp.run(["git", "-C", str(seed), "config", "user.email", "test@example.com"], check=True)
    sp.run(["git", "-C", str(seed), "config", "user.name", "test"], check=True)
    if payload is not None:
        (seed / "versions.json").write_text(json.dumps(payload), encoding="utf-8")
    else:
        (seed / "README.md").write_text("no versions.json here\n", encoding="utf-8")
    sp.run(["git", "-C", str(seed), "add", "-A"], check=True)
    sp.run(["git", "-C", str(seed), "commit", "-q", "-m", "seed"], check=True)
    sp.run(
        ["git", "-C", str(seed), "push", "-q", str(bare), "HEAD:main"],
        check=True,
    )
    return bare


def test_fetch_remote_manifest_clones_repo_url_directly(tmp_path):
    """repo_url 原樣傳給 git clone，不做任何 URL 拼裝或改寫（ARCH-BAL-016：
    URL 推導只此一份 —— 改走 git clone 後這份推導直接歸零，clone 的目標
    就是呼叫端傳入的同一個 repo_url，沒有第二份邏輯可能與它分岔）。"""
    bare = _init_bare_repo_with_versions_json(tmp_path, {"demo": {"hash": "abc"}})

    manifest = fetch_remote_manifest(str(bare))

    assert manifest == {"demo": {"hash": "abc"}}


def test_fetch_remote_manifest_returns_empty_dict_when_versions_json_absent(tmp_path):
    bare = _init_bare_repo_with_versions_json(tmp_path, None)

    assert fetch_remote_manifest(str(bare)) == {}


def test_fetch_remote_manifest_raises_runtime_error_on_clone_failure(tmp_path):
    """不存在的 repo 路徑：git clone 非零結束碼須轉為可被呼叫端 catch 的例外，
    不可用 sys.exit（run_git 的既有行為）直接砍掉整個行程——
    `sync_status_report` 的呼叫端是 `except Exception` 包住這個呼叫，指望的是
    例外而非行程終止。（可攜性閘門先前也是呼叫端之一，現已改讀 push 本體
    clone 下來的 versions.json，不再經過本函式。）"""
    with pytest.raises(RuntimeError):
        fetch_remote_manifest(str(tmp_path / "does-not-exist"))


def test_fetch_remote_manifest_sees_content_immediately_after_remote_changes(tmp_path):
    """回歸測試（0.2.1-W3-1106）：改走 raw.githubusercontent.com 的舊實作在
    CDN 快取窗內（實測最長 308 秒）會回傳推送前的內容，使剛推送完成的 skill
    被 `sync_status_report` 誤判為 SHOULD PULL；照建議操作會用舊內容覆蓋
    剛推送的新內容。本地 bare repo 沒有 CDN，故無法重現快取窗本身，但能驗證
    `fetch_remote_manifest` 走的是「每次都問 live ref」的路徑：對同一個
    repo_url，遠端內容變更後緊接著再呼叫一次，必須立刻讀到新值，不得回傳
    任何快取層級的舊值。"""
    import subprocess as sp

    bare = _init_bare_repo_with_versions_json(tmp_path, {"demo-skill": {"hash": "old-hash"}})

    assert fetch_remote_manifest(str(bare)) == {"demo-skill": {"hash": "old-hash"}}

    seed = tmp_path / "seed"
    (seed / "versions.json").write_text(
        json.dumps({"demo-skill": {"hash": "new-hash"}}), encoding="utf-8"
    )
    sp.run(["git", "-C", str(seed), "add", "-A"], check=True)
    sp.run(["git", "-C", str(seed), "commit", "-q", "-m", "push new content"], check=True)
    sp.run(["git", "-C", str(seed), "push", "-q", str(bare), "HEAD:main"], check=True)

    assert fetch_remote_manifest(str(bare)) == {"demo-skill": {"hash": "new-hash"}}


def test_preview_labels_dst_only_as_prune_when_enabled(capsys):
    """預覽標籤必須隨 plan 的 prunable 欄位改變，否則使用者看到 preserved 卻發生刪除。"""
    plan_pruning = {
        "added": [], "modified": [], "unchanged": [],
        "dst_only": ["hooks/old.py"], "prunable": ["hooks/old.py"],
    }
    plan_preserving = {
        "added": [], "modified": [], "unchanged": [],
        "dst_only": ["hooks/old.py"], "prunable": [],
    }

    print_diff_preview(plan_pruning, direction="push")
    pruning_output = capsys.readouterr().out

    print_diff_preview(plan_preserving, direction="push")
    preserving_output = capsys.readouterr().out

    assert "prune" in pruning_output.lower()
    assert "preserved" in preserving_output.lower()
    assert "preserved" not in pruning_output.lower()


def test_print_diff_preview_rejects_prune_kwarg():
    """print_diff_preview 不再接收 prune 旗標：判斷改由 plan 的 prunable 欄位承擔。"""
    diff = {"added": [], "modified": [], "unchanged": [], "dst_only": []}

    with pytest.raises(TypeError):
        print_diff_preview(diff, direction="push", prune=True)


# --- _diff_line_counts（0.2.1-W3-671：preview 變更可見性） -------------------
#
# 兩次真實事故都是 preview 只顯示檔名所致：push 顯示「~ SKILL.md」兩行卻以
# 舊版覆蓋發佈庫、pull 顯示「31 file(s) updated」卻刪掉 1782 行。增刪行數
# 才是區分「例行同步」與「大幅回退」的數字，本節固化 _diff_line_counts 本身
# 的正確性——特別是「總行數相同但內容互換」不得誤報為無變化。


def test_diff_line_counts_identical_content_is_zero_zero(tmp_path):
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text("line1\nline2\n")
    b.write_text("line1\nline2\n")

    assert _diff_line_counts(a, b) == (0, 0)


def test_diff_line_counts_pure_addition(tmp_path):
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text("line1\n")
    b.write_text("line1\nline2\nline3\n")

    assert _diff_line_counts(a, b) == (2, 0)


def test_diff_line_counts_pure_removal(tmp_path):
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text("line1\nline2\nline3\n")
    b.write_text("line1\n")

    assert _diff_line_counts(a, b) == (0, 2)


def test_diff_line_counts_same_total_lines_but_different_content_not_reported_as_zero(
    tmp_path,
):
    """回歸關鍵案例：總行數相同，內容整份替換，不得誤報 (0, 0)。"""
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text("old line 1\nold line 2\nold line 3\n")
    b.write_text("brand new 1\nbrand new 2\nbrand new 3\n")

    added, removed = _diff_line_counts(a, b)

    assert added > 0
    assert removed > 0


def test_diff_line_counts_returns_none_for_binary_content(tmp_path):
    a = tmp_path / "a.bin"
    b = tmp_path / "b.bin"
    a.write_bytes(b"\xff\xfe\x00\x01binary")
    b.write_bytes(b"\xff\xfe\x00\x02binary")

    assert _diff_line_counts(a, b) is None


def test_diff_line_counts_returns_none_for_missing_file(tmp_path):
    a = tmp_path / "does-not-exist.md"
    b = tmp_path / "b.md"
    b.write_text("content\n")

    assert _diff_line_counts(a, b) is None


# --- print_diff_preview 行數顯示（0.2.1-W3-671） ------------------------------


def test_preview_shows_line_counts_when_src_dst_provided(tmp_path, capsys):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (src / "SKILL.md").write_text("line1\nline2\nline3\n")
    (dst / "SKILL.md").write_text("line1\n")

    diff = compute_diff(src, dst)
    print_diff_preview(diff, direction="pull", src=src, dst=dst)

    out = capsys.readouterr().out
    assert "+2/-0 lines" in out


def test_preview_omits_line_counts_when_src_dst_not_provided(capsys):
    """向後相容（acceptance 3）：既有呼叫端（未傳 src/dst）輸出格式不變。"""
    diff = {
        "added": [], "modified": ["SKILL.md"], "unchanged": [], "dst_only": [],
    }

    print_diff_preview(diff, direction="pull")

    out = capsys.readouterr().out
    assert "~ SKILL.md" in out
    assert "lines)" not in out


# --- _diverge_warning（純函式，0.2.1-W3-671） --------------------------------


def test_diverge_warning_none_when_direction_matches_expected():
    assert _diverge_warning("pull", expected="pull") is None
    assert _diverge_warning("push", expected="push") is None


def test_diverge_warning_none_when_unknown():
    assert _diverge_warning("unknown", expected="pull") is None
    assert _diverge_warning("unknown", expected="push") is None


def test_diverge_warning_when_pushing_but_should_pull():
    """事故一：push 時本地其實落後於遠端（base 顯示遠端已前進），應建議改 pull。"""
    warning = _diverge_warning("pull", expected="push")
    assert warning is not None
    assert "pull" in warning


def test_diverge_warning_when_pulling_but_should_push():
    """事故二：pull 時本地其實領先於遠端（base 顯示本地已前進），應建議改 push。"""
    warning = _diverge_warning("push", expected="pull")
    assert warning is not None
    assert "push" in warning


def test_diverge_warning_conflict_mentions_both_sides():
    warning = _diverge_warning("conflict", expected="push")
    assert warning is not None
    assert "independently" in warning


# --- SUSPECT REVERT（0.2.1-W3-1302：git log 祖先關係偵測回退） ---------------
#
# 三方比對（_resolve_diverge_direction）只判斷「哪一側自 base 後移動過」，
# 不判斷「移動後的內容是否仍是 base 的超集」。一個沒有合法 .skill-sync-base
# marker 的推送方（如從未透過本 CLI 同步過的既有消費者）用舊副本覆蓋
# 發佈庫時，另一個持有合法 marker 的消費者看到的是字面正確、語意錯誤的
# "pull"：remote 確實移動過，只是移動方向是倒退。_check_suspect_revert
# 用發佈庫既有的 git 樹狀物件雜湊補上這道檢查，不需新增持久化格式。


def _git(args: list[str], cwd) -> None:
    __import__("subprocess").run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _init_bare_with_head(bare: Path) -> None:
    _git(["init", "--bare", "-q", str(bare)], cwd=None)
    _git(["symbolic-ref", "HEAD", "refs/heads/main"], cwd=bare)


def _init_consumer(consumer_dir: Path) -> None:
    consumer_dir.mkdir(parents=True, exist_ok=True)
    _git(["init", "-q", str(consumer_dir)], cwd=None)
    _git(["config", "user.email", "test@example.com"], cwd=consumer_dir)
    _git(["config", "user.name", "test"], cwd=consumer_dir)


def test_check_suspect_revert_detects_content_matching_older_commit(tmp_path):
    """單元測試：直接對一個真實 bare repo 驗證 _check_suspect_revert 本身
    （不經過完整 push/pull 流程）。v1 -> v2 -> v1（回退）三次提交後，
    v1 的樹狀雜湊在較早的提交中已經出現過，須命中。"""
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    seed = tmp_path / "seed"
    _init_consumer(seed)

    skill_dir = seed / "demo-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("v1\n")
    _git(["add", "-A"], cwd=seed)
    _git(["commit", "-q", "-m", "v1"], cwd=seed)
    _git(["push", "-q", str(bare), "HEAD:main"], cwd=seed)

    (skill_dir / "SKILL.md").write_text("v2\n")
    _git(["add", "-A"], cwd=seed)
    _git(["commit", "-q", "-m", "v2"], cwd=seed)
    _git(["push", "-q", str(bare), "HEAD:main"], cwd=seed)

    (skill_dir / "SKILL.md").write_text("v1\n")  # 回退：內容與第一次提交相同
    _git(["add", "-A"], cwd=seed)
    _git(["commit", "-q", "-m", "revert to v1"], cwd=seed)
    _git(["push", "-q", str(bare), "HEAD:main"], cwd=seed)

    result = _check_suspect_revert(str(bare), "demo-skill")

    assert result is not None
    assert "(" in result and ")" in result  # 短 SHA + 時間戳格式


def test_check_suspect_revert_none_when_content_genuinely_new(tmp_path):
    """v1 -> v2，remote 目前是 v2，不是任何更舊提交的重複：不應誤報。"""
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    seed = tmp_path / "seed"
    _init_consumer(seed)

    skill_dir = seed / "demo-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("v1\n")
    _git(["add", "-A"], cwd=seed)
    _git(["commit", "-q", "-m", "v1"], cwd=seed)
    _git(["push", "-q", str(bare), "HEAD:main"], cwd=seed)

    (skill_dir / "SKILL.md").write_text("v2\n")
    _git(["add", "-A"], cwd=seed)
    _git(["commit", "-q", "-m", "v2"], cwd=seed)
    _git(["push", "-q", str(bare), "HEAD:main"], cwd=seed)

    assert _check_suspect_revert(str(bare), "demo-skill") is None


def test_check_suspect_revert_none_when_only_one_commit(tmp_path):
    """只有一筆歷史（首次推送）：沒有「更舊」可比對，不誤報。"""
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    seed = tmp_path / "seed"
    _init_consumer(seed)

    skill_dir = seed / "demo-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("v1\n")
    _git(["add", "-A"], cwd=seed)
    _git(["commit", "-q", "-m", "v1"], cwd=seed)
    _git(["push", "-q", str(bare), "HEAD:main"], cwd=seed)

    assert _check_suspect_revert(str(bare), "demo-skill") is None


def test_check_suspect_revert_none_on_clone_failure(tmp_path):
    """repo_url 不存在：吞下例外回傳 None，不讓報告連帶失敗。"""
    assert _check_suspect_revert(str(tmp_path / "does-not-exist"), "demo-skill") is None


# --- _check_push_revert（0.2.1-W3-1303：push 端縱深防禦） --------------------
#
# 與 _check_suspect_revert 共用 _cloned_skill_history 走訪歷史，但比對對象
# 是「本地檔案系統內容」而非「remote 現況」，不能用樹狀雜湊直接比對，改為
# 逐一 checkout 歷史提交後用 compute_content_hash 比對。


def test_check_push_revert_detects_local_content_matching_older_commit(tmp_path):
    """v1 -> v2 -> v3；本地內容等於 v1（比 HEAD 更舊兩步）：須命中。"""
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    seed = tmp_path / "seed"
    _init_consumer(seed)

    skill_dir = seed / "demo-skill"
    skill_dir.mkdir()
    for body in ("v1", "v2", "v3"):
        (skill_dir / "SKILL.md").write_text(f"{body}\n")
        _git(["add", "-A"], cwd=seed)
        _git(["commit", "-q", "-m", body], cwd=seed)
        _git(["push", "-q", str(bare), "HEAD:main"], cwd=seed)

    local_dir = tmp_path / "local" / "demo-skill"
    local_dir.mkdir(parents=True)
    (local_dir / "SKILL.md").write_text("v1\n")
    local_hash = compute_content_hash(local_dir)

    result = _check_push_revert(str(bare), "demo-skill", local_hash)

    assert result is not None
    assert "(" in result and ")" in result


def test_check_push_revert_none_when_local_matches_latest_commit(tmp_path):
    """本地內容等於最新提交（HEAD）：不是回退，交由既有機制處理，本函式不命中。"""
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    seed = tmp_path / "seed"
    _init_consumer(seed)

    skill_dir = seed / "demo-skill"
    skill_dir.mkdir()
    for body in ("v1", "v2"):
        (skill_dir / "SKILL.md").write_text(f"{body}\n")
        _git(["add", "-A"], cwd=seed)
        _git(["commit", "-q", "-m", body], cwd=seed)
        _git(["push", "-q", str(bare), "HEAD:main"], cwd=seed)

    local_dir = tmp_path / "local" / "demo-skill"
    local_dir.mkdir(parents=True)
    (local_dir / "SKILL.md").write_text("v2\n")  # 等於 HEAD
    local_hash = compute_content_hash(local_dir)

    assert _check_push_revert(str(bare), "demo-skill", local_hash) is None


def test_check_push_revert_none_when_content_genuinely_new(tmp_path):
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    seed = tmp_path / "seed"
    _init_consumer(seed)

    skill_dir = seed / "demo-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("v1\n")
    _git(["add", "-A"], cwd=seed)
    _git(["commit", "-q", "-m", "v1"], cwd=seed)
    _git(["push", "-q", str(bare), "HEAD:main"], cwd=seed)

    local_dir = tmp_path / "local" / "demo-skill"
    local_dir.mkdir(parents=True)
    (local_dir / "SKILL.md").write_text("brand new content\n")
    local_hash = compute_content_hash(local_dir)

    assert _check_push_revert(str(bare), "demo-skill", local_hash) is None


def test_check_push_revert_none_on_clone_failure(tmp_path):
    assert _check_push_revert(str(tmp_path / "does-not-exist"), "demo-skill", "abc") is None


def test_cmd_push_warns_on_revert_when_no_sync_base_recorded(tmp_path, monkeypatch, capsys):
    """整合測試，重現 0.2.1-W3-1132 場景一：乙無合法 marker 拿舊副本
    push --force 覆蓋，push 過程須印出方向警告而非靜默。"""
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    jia = tmp_path / "jia"
    yi = tmp_path / "yi"
    for consumer in (jia, yi):
        _init_consumer(consumer)
        (consumer / ".claude" / "skills").mkdir(parents=True)

    monkeypatch.setenv("SKILL_SYNC_REPO", str(bare))
    import skill_sync.cli as cli_module

    def push_in(consumer_skills: Path, version: str, body: str, message: str) -> None:
        _write_skill_with_frontmatter_version(consumer_skills, "demo-skill", version, body)
        monkeypatch.setattr(cli_module, "get_skills_dir", lambda: consumer_skills)
        cli_module.cmd_push(
            argparse.Namespace(name="demo-skill", message=message, force=True, prune=False)
        )

    jia_skills = jia / ".claude" / "skills"
    yi_skills = yi / ".claude" / "skills"

    push_in(jia_skills, "1.0.0", "body v1", "v1")
    _write_skill_with_frontmatter_version(yi_skills, "demo-skill", "1.0.0", "body v1")  # 乙存底，無 marker
    push_in(jia_skills, "1.1.0", "body v2", "v2")

    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: yi_skills)
    cli_module.cmd_push(
        argparse.Namespace(name="demo-skill", message="yi accidental revert", force=True, prune=False)
    )

    err = capsys.readouterr().err
    assert "WARNING" in err
    assert "matches an older historical version" in err
    assert "--force ignored" in err


def test_cmd_push_skips_revert_check_when_sync_base_exists(tmp_path, monkeypatch):
    """acceptance 2：有合法 marker 時 _check_push_revert 完全不被呼叫——
    既有三態判定（_print_divergence_warning）已正確處理，不重複查詢。"""
    import skill_sync.cli as cli_module

    called = []
    monkeypatch.setattr(
        cli_module, "_check_push_revert", lambda *a, **k: called.append(1) or None
    )

    skills_dir = tmp_path / "skills"
    local_skill = skills_dir / "demo-skill"
    local_skill.mkdir(parents=True)
    (local_skill / "SKILL.md").write_text("content\n")
    _write_sync_base(local_skill, compute_content_hash(local_skill))  # 合法 marker
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("content\n")  # 與本地相同，無變更
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_recording(monkeypatch)

    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cli_module.cmd_push(args)

    assert called == []


def test_sync_status_report_reclassifies_pull_as_suspect_revert_on_regression(
    tmp_path, monkeypatch
):
    """端到端整合測試（0.2.1-W3-1132 場景一重現，RED -> GREEN）：甲 push v1
    再 push v2；乙從未同步過此 skill（無 marker），拿 v1 舊副本 push --force
    覆蓋。甲方報告不應顯示可信的 [SHOULD PULL]，須改標 suspect_revert 並附
    命中的歷史 commit。"""
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    jia = tmp_path / "jia"
    yi = tmp_path / "yi"
    for consumer in (jia, yi):
        _init_consumer(consumer)
        (consumer / ".claude" / "skills").mkdir(parents=True)

    monkeypatch.setenv("SKILL_SYNC_REPO", str(bare))
    import skill_sync.cli as cli_module

    def push_in(consumer: Path, version: str, body: str, message: str) -> None:
        skills_dir = consumer / ".claude" / "skills"
        _write_skill_with_frontmatter_version(skills_dir, "demo-skill", version, body)
        monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)
        cli_module.cmd_push(
            argparse.Namespace(name="demo-skill", message=message, force=True, prune=False)
        )

    push_in(jia, "1.0.0", "body v1", "v1")

    # 乙拿 v1 副本存底，從未透過 skill-sync 同步過此 skill（不建立 marker）
    yi_skill_dir = yi / ".claude" / "skills"
    _write_skill_with_frontmatter_version(yi_skill_dir, "demo-skill", "1.0.0", "body v1")

    push_in(jia, "1.1.0", "body v2", "v2")

    # 乙用舊副本覆蓋回退（無 marker，push --force 無警告，見 0.2.1-W3-1132）
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: yi_skill_dir)
    cli_module.cmd_push(
        argparse.Namespace(name="demo-skill", message="yi accidental revert", force=True, prune=False)
    )

    jia_skill_dir = jia / ".claude" / "skills"
    status = cli_module.sync_status_report(jia_skill_dir)

    assert len(status.diverged) == 1
    entry = status.diverged[0]
    assert entry.direction == "suspect_revert"
    assert entry.suspect_revert_commit is not None


# --- _stale_version_warning（純函式，0.1.0-W3-031） ---------------------------
#
# W3-025 判定的六支分歧全數是同一形態：內容改了、版號沒動。版號相同時它不只
# 無鑑別力，而是主動宣稱兩邊一致，使分歧不會被例行同步檢查發現。


def test_stale_version_warning_none_when_versions_differ(tmp_path):
    """版號已經跟著內容一起 bump：不該每次 push 都跳警告。"""
    source = _write_skill(tmp_path, "demo-skill", "1.1.0", "body")

    assert _stale_version_warning(source, "1.1.0", "1.0.0") is None


def test_stale_version_warning_none_when_no_base_recorded(tmp_path):
    """從未走過本機制的既有 skill（無 .skill-sync-base）：無從判定是否變更過，維持靜默。"""
    source = _write_skill(tmp_path, "demo-skill", "1.0.0", "body")

    assert _stale_version_warning(source, "1.0.0", "1.0.0") is None


def test_stale_version_warning_none_when_content_matches_base(tmp_path):
    """內容雜湊與 .skill-sync-base 相同：自上次同步後未變更，無需警告。"""
    source = _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    _write_sync_base(source, compute_content_hash(source))

    assert _stale_version_warning(source, "1.0.0", "1.0.0") is None


def test_stale_version_warning_fires_when_content_drifted_and_version_same(tmp_path):
    """內容雜湊與 .skill-sync-base 不同、版號與遠端相同：命中六支分歧的共通形態。"""
    source = _write_skill(tmp_path, "demo-skill", "1.0.0", "body")
    _write_sync_base(source, "0" * 64)  # 任意不同雜湊，代表上次同步時內容並非現狀

    warning = _stale_version_warning(source, "1.0.0", "1.0.0")

    assert warning is not None
    assert "1.0.0" in warning


def test_stale_version_warning_fires_with_frontmatter_metadata_version_fixture(tmp_path):
    """同上案例，改用 frontmatter 縮排 metadata.version 的真實生產形狀建 fixture。

    重現本專案實際迴歸：舊 regex 只認行首 `version:`，本專案 SKILL.md 主流
    寫法是縮排在 metadata 之下，`_extract_single_version` 對這類檔案一律
    回傳 None，使本閘門（依賴 local_ver/remote_ver 非 None）從未真正生效。
    """
    source = _write_skill_with_frontmatter_version(tmp_path, "demo-skill", "1.0.0", "body")
    _write_sync_base(source, "0" * 64)
    local_ver = _extract_single_version(source / "SKILL.md")
    assert local_ver == "1.0.0"

    warning = _stale_version_warning(source, local_ver, "1.0.0")

    assert warning is not None
    assert "1.0.0" in warning


# --- _extract_version_string（frontmatter 縮排 metadata.version） -----------


def test_extract_version_string_reads_indented_frontmatter_metadata_version():
    """本專案主流寫法：version 縮排在 frontmatter 的 metadata 之下。"""
    text = "---\nname: demo\nmetadata:\n  version: 2.3.1\n---\n\n# demo\n"

    assert _extract_version_string(text) == "2.3.1"


def test_extract_version_string_reads_bare_frontmatter_version():
    """既有的行首寫法（frontmatter 內、無縮排）仍須維持支援，不因收窄範圍而失效。"""
    text = "---\nname: demo\nversion: 3.5.0\n---\n\n# demo\n"

    assert _extract_version_string(text) == "3.5.0"


def test_extract_version_string_ignores_body_text_without_frontmatter_version():
    """正文含 `version:` 字樣、但 frontmatter 未宣告版本：不得誤抓，回傳 None。"""
    text = (
        "---\nname: demo\n---\n\n"
        "# demo\n\n"
        "設定檔範例：`version: 9.9.9`（僅示範用途，非本 skill 版號）\n"
    )

    assert _extract_version_string(text) is None


def test_extract_version_string_none_when_no_frontmatter_block():
    """無 frontmatter 區塊（不以 `---` 開頭）：直接回傳 None，不誤搜全文。"""
    text = "# demo\n\nversion: 1.0.0\n"

    assert _extract_version_string(text) is None


# --- _extract_version_string（frontmatter 優先、**Version** 行只取 semver） -----


def test_extract_version_string_prefers_frontmatter_over_body_changelog_example():
    """正文以 changelog 範例引用 `**Version**:` 行時，仍取 frontmatter 的版號。"""
    text = (
        "---\nname: demo\nmetadata:\n  version: 2.3.1\n---\n\n# demo\n\n"
        "CHANGELOG 條目寫法：\n\n```markdown\n**Version**: 1.0.0 — 範例\n```\n"
    )

    assert _extract_version_string(text) == "2.3.1"


def test_extract_version_string_body_line_strips_fullwidth_date_suffix():
    """frontmatter 無版號、正文舊格式行帶全形日期尾綴：只取 semver。"""
    text = "---\nname: demo\n---\n\n# demo\n\n**Version**: 1.3.5（2026-11-19）— 說明\n"

    assert _extract_version_string(text) == "1.3.5"


def test_extract_version_string_body_line_skips_inline_mention():
    """行內提到 `**Version**:` 字面的說明句不算版號行。"""
    text = (
        "---\nname: demo\n---\n\n# demo\n\n"
        "版號寫在 `**Version**:` 條目。\n\n**Version**: 0.4.2\n"
    )

    assert _extract_version_string(text) == "0.4.2"


# --- 增量禁用詞掃描（0.2.1-W3-1304） ------------------------------------------
#
# 詞表與豁免規則字面複製自 .claude/hooks/skill-banned-term-scan-hook.py（見
# cli.py 該節註解說明為何不 import）；一致性由專案層級測試斷言，不在本檔內。
# 本節測試聚焦「增量」這個 skill-sync 特有的行為：只掃新增/修改的行，既有
# 基線債務（本次 push 未動到的既有行）不得誤報。


def test_new_line_numbers_from_diff_marks_insert_and_replace_only():
    before = ["a", "b", "c"]
    after = ["a", "X", "c", "Y"]  # b -> X（replace），末尾新增 Y（insert）

    assert _new_line_numbers_from_diff(before, after) == {2, 4}


def test_scan_push_for_banned_terms_flags_new_line_in_added_file(tmp_path):
    source = tmp_path / "source"
    target = tmp_path / "target"
    (source / "demo-skill").mkdir(parents=True)
    (target / "demo-skill").mkdir(parents=True)  # target 端此檔不存在
    (source / "demo-skill" / "NEW.md").write_text("這份文檔說明流程\n")

    diff = compute_diff(source / "demo-skill", target / "demo-skill")
    hits = scan_push_for_banned_terms(source / "demo-skill", target / "demo-skill", diff)

    assert len(hits) == 1
    assert hits[0].term == "文檔"
    assert hits[0].suggestion == "文件"


def test_scan_push_for_banned_terms_flags_only_new_line_in_modified_file(tmp_path):
    """既有基線債務（本次 push 未新增/修改的既有行）不觸發報告。"""
    source = tmp_path / "source" / "demo-skill"
    target = tmp_path / "target" / "demo-skill"
    source.mkdir(parents=True)
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("既有內容\n默認值為 1\n")  # 既有基線債務：默認
    (source / "SKILL.md").write_text("既有內容\n默認值為 1\n新增一行含代碼字樣\n")

    diff = compute_diff(source, target)
    hits = scan_push_for_banned_terms(source, target, diff)

    assert len(hits) == 1
    assert hits[0].term == "代碼"
    assert hits[0].line == 3


def test_scan_push_for_banned_terms_ignores_fenced_code_block(tmp_path):
    source = tmp_path / "source" / "demo-skill"
    target = tmp_path / "target" / "demo-skill"
    source.mkdir(parents=True)
    target.mkdir(parents=True)
    (source / "NEW.md").write_text("```\n默認\n```\n")

    diff = compute_diff(source, target)
    hits = scan_push_for_banned_terms(source, target, diff)

    assert hits == []


def test_scan_push_for_banned_terms_ignores_inline_code_span(tmp_path):
    source = tmp_path / "source" / "demo-skill"
    target = tmp_path / "target" / "demo-skill"
    source.mkdir(parents=True)
    target.mkdir(parents=True)
    (source / "NEW.md").write_text("範例指令 `grep 默認` 僅供示範\n")

    diff = compute_diff(source, target)
    hits = scan_push_for_banned_terms(source, target, diff)

    assert hits == []


def test_scan_push_for_banned_terms_ignores_inline_marker(tmp_path):
    source = tmp_path / "source" / "demo-skill"
    target = tmp_path / "target" / "demo-skill"
    source.mkdir(parents=True)
    target.mkdir(parents=True)
    (source / "NEW.md").write_text(
        "地區對照：默認 <!-- banned-term-exempt: 術語對照樣本 -->\n"
    )

    diff = compute_diff(source, target)
    hits = scan_push_for_banned_terms(source, target, diff)

    assert hits == []


def test_scan_push_for_banned_terms_skips_non_markdown_files(tmp_path):
    source = tmp_path / "source" / "demo-skill"
    target = tmp_path / "target" / "demo-skill"
    source.mkdir(parents=True)
    target.mkdir(parents=True)
    (source / "script.py").write_text("# 這是代碼註解\n")

    diff = compute_diff(source, target)
    hits = scan_push_for_banned_terms(source, target, diff)

    assert hits == []


def test_cmd_push_reports_banned_term_without_blocking(tmp_path, monkeypatch, capsys):
    """新增行含禁用詞：push 仍完整完成（report-only，不中止）。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    local_skill = skills_dir / "demo-skill"
    local_skill.mkdir(parents=True)
    (local_skill / "NEW.md").write_text("這份文檔說明流程\n")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)  # target 端此 skill 目錄存在但無此檔
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_recording(monkeypatch)

    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    err = capsys.readouterr().err
    out = capsys.readouterr().out
    assert "[BannedTerm]" in err
    assert "文檔" in err and "文件" in err
    assert "Aborted" not in out and "Aborted" not in err


# --- cmd_pull / cmd_push 方向警示整合（0.2.1-W3-671） ------------------------


def test_cmd_push_warns_when_local_lags_remote(tmp_path, monkeypatch, capsys):
    """事故一重現：push 時 base==local（本地自上次同步後未變）而 remote 已前進，
    繼續 push 會以舊內容覆蓋發佈庫，preview 必須顯著標示。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    local_skill = skills_dir / "demo-skill"
    local_skill.mkdir(parents=True)
    (local_skill / "SKILL.md").write_text("stale content\n")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    base_hash = compute_content_hash(local_skill)
    _write_sync_base(local_skill, base_hash)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("remote moved on\n")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_noop(monkeypatch)
    monkeypatch.setattr("builtins.input", lambda *_: "n")  # 不套用，只看 preview

    args = _RecordingArgs(name="demo-skill", prune=False, force=False)
    with pytest.raises(SystemExit):
        cmd_push(args)

    err = capsys.readouterr().err
    assert "WARNING" in err
    assert "pull" in err


def test_cmd_pull_warns_when_local_leads_remote(tmp_path, monkeypatch, capsys):
    """事故二重現：pull 時 base==remote（遠端自上次同步後未變）而本地已獨立前進，
    繼續 pull 會以舊內容覆蓋本地新增內容，preview 必須顯著標示。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    local_skill = skills_dir / "demo-skill"
    local_skill.mkdir(parents=True)
    (local_skill / "SKILL.md").write_text("local grew a lot\nline2\nline3\n")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("original content\n")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_noop(monkeypatch)

    base_hash = compute_content_hash(remote_skill)  # base == remote（遠端未變）
    _write_sync_base(local_skill, base_hash)
    monkeypatch.setattr("builtins.input", lambda *_: "n")  # 不套用，只看 preview

    args = argparse.Namespace(name="demo-skill", force=False)
    with pytest.raises(SystemExit):
        cmd_pull(args)

    err = capsys.readouterr().err
    assert "WARNING" in err
    assert "push" in err


def test_cmd_push_silent_when_no_base_recorded(tmp_path, monkeypatch, capsys):
    """無 base 記錄（既有 skill 從未走過本機制）時不應出現方向警示（向後相容）。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    local_skill = skills_dir / "demo-skill"
    local_skill.mkdir(parents=True)
    (local_skill / "SKILL.md").write_text("local content\n")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("remote content\n")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_noop(monkeypatch)
    monkeypatch.setattr("builtins.input", lambda *_: "n")

    args = _RecordingArgs(name="demo-skill", prune=False, force=False)
    with pytest.raises(SystemExit):
        cmd_push(args)

    err = capsys.readouterr().err
    assert "WARNING" not in err


def test_cmd_push_silent_when_direction_matches_push(tmp_path, monkeypatch, capsys):
    """base==remote（遠端未變、本地已前進）而正在 push：方向與操作一致，不應警示。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    local_skill = skills_dir / "demo-skill"
    local_skill.mkdir(parents=True)
    (local_skill / "SKILL.md").write_text("local moved on\n")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("original content\n")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_noop(monkeypatch)
    monkeypatch.setattr("builtins.input", lambda *_: "n")

    base_hash = compute_content_hash(remote_skill)
    _write_sync_base(local_skill, base_hash)

    args = _RecordingArgs(name="demo-skill", prune=False, force=False)
    with pytest.raises(SystemExit):
        cmd_push(args)

    err = capsys.readouterr().err
    assert "WARNING" not in err


# --- push --force 的第三層語意：警告停點降級（0.2.1-W3-1270） ------------------
#
# --force 不影響方向警告或 stale-version 警告本身（檢查照跑、輸出照印），但
# 拿掉了警告後緊接的 [y/N] 停點——原本使用者必然讀到才能繼續，拿掉停點後
# 同樣的字只是 push 成功訊息前滾過去的幾行 stderr。修法對準這個停點，而非
# 對準檢查本身：結尾摘要重述被忽略的警告則數，並落地 force-log。


def test_cmd_push_force_summarizes_ignored_divergence_warning(tmp_path, monkeypatch, capsys):
    """事故一情境（base==local、remote 已前進）改用 --force：不再是安靜的
    [WARNING] 滾過去，結尾必須重述『已忽略』且寫入 force-log。"""
    import skill_sync.cli as cli_module

    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "hook-logs"))
    skills_dir = tmp_path / "skills"
    local_skill = skills_dir / "demo-skill"
    local_skill.mkdir(parents=True)
    (local_skill / "SKILL.md").write_text("stale content\n")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    base_hash = compute_content_hash(local_skill)
    _write_sync_base(local_skill, base_hash)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("remote moved on\n")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_noop(monkeypatch)

    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    err = capsys.readouterr().err
    assert "WARNING" in err  # 原本的方向警告仍照常印出
    assert "--force ignored 1 direction warning" in err

    log_files = list((tmp_path / "hook-logs").glob("skill-sync-divergence-force.jsonl"))
    assert len(log_files) == 1
    record = json.loads(log_files[0].read_text().splitlines()[0])
    assert record["skill"] == "demo-skill"
    assert record["divergence_warning_ignored"] is True
    assert record["stale_version_warning_ignored"] is False


def test_cmd_push_force_summarizes_ignored_stale_version_warning(tmp_path, monkeypatch, capsys):
    """stale-version 警告單獨命中（不夾帶分歧警告）且帶 --force：同樣需要
    結尾重述與 force-log。base 設為等於 remote hash（只有本地前進，方向
    "push" 與 expected 相符，分歧警告不會觸發），版號相同但內容已變則觸發
    stale-version 警告，隔離出「只有這一種警告」的情境。"""
    import skill_sync.cli as cli_module

    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "hook-logs"))
    source = _write_skill(tmp_path / "skills", "demo-skill", "1.0.0", "new body")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: tmp_path / "skills")

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("**Version**: 1.0.0\n\nold body\n")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_noop(monkeypatch)

    _write_sync_base(source, compute_content_hash(remote_skill))

    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    err = capsys.readouterr().err
    assert "Content changed since last sync" in err
    assert "--force ignored 1 direction warning" in err

    log_files = list((tmp_path / "hook-logs").glob("skill-sync-divergence-force.jsonl"))
    record = json.loads(log_files[0].read_text().splitlines()[0])
    assert record["divergence_warning_ignored"] is False
    assert record["stale_version_warning_ignored"] is True


def test_cmd_push_force_silent_when_no_warnings(tmp_path, monkeypatch, capsys):
    """--force 但沒有任何方向/版本警告命中：不印摘要、不寫 force-log
    （既有安靜成功輸出不因本次修改而改變）。"""
    import skill_sync.cli as cli_module

    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "hook-logs"))
    source = _write_skill(tmp_path / "skills", "demo-skill", "1.0.0", "new body")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: tmp_path / "skills")

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("**Version**: 1.0.0\n\nold body\n")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_noop(monkeypatch)

    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    err = capsys.readouterr().err
    assert "ignored" not in err
    assert not (tmp_path / "hook-logs").exists()


def test_write_divergence_force_log_appends_jsonl_record(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "hook-logs"))

    _write_divergence_force_log("demo", divergence_warned=True, stale_version_warned=False)

    log_files = list((tmp_path / "hook-logs").glob("*.jsonl"))
    assert len(log_files) == 1
    record = json.loads(log_files[0].read_text().splitlines()[0])
    assert record["skill"] == "demo"
    assert record["divergence_warning_ignored"] is True
    assert record["stale_version_warning_ignored"] is False


# --- cmd_push 版號未變閘門整合（0.1.0-W3-031） --------------------------------


def test_cmd_push_warns_when_version_unchanged_but_content_drifted(tmp_path, monkeypatch, capsys):
    """W3-025 六支分歧的共通形態重現：內容自上次同步已變更，但版號與遠端相同時，
    push preview 必須警告——版號相同不只無鑑別力，還主動宣稱兩邊一致。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    source = _write_skill(skills_dir, "demo-skill", "1.0.0", "local modified body")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = _write_skill(scratch / "repo", "demo-skill", "1.0.0", "original body")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_recording(monkeypatch)

    _write_sync_base(source, compute_content_hash(remote_skill))

    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    err = capsys.readouterr().err
    assert "WARNING" in err
    assert "1.0.0" in err


def test_cmd_push_silent_when_version_already_bumped_despite_content_drift(
    tmp_path, monkeypatch, capsys
):
    """版號已跟著內容一起 bump 時不觸發警告，避免每次 push 都跳（第二條驗收）。"""
    import skill_sync.cli as cli_module

    skills_dir = tmp_path / "skills"
    source = _write_skill(skills_dir, "demo-skill", "1.1.0", "local modified body")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = _write_skill(scratch / "repo", "demo-skill", "1.0.0", "original body")
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_recording(monkeypatch)

    _write_sync_base(source, compute_content_hash(remote_skill))

    args = _RecordingArgs(name="demo-skill", prune=False, force=True)
    cmd_push(args)

    err = capsys.readouterr().err
    assert "WARNING" not in err


# --- update_sync_manifest（不觸發真實 git/網路操作） -------------------------


def test_update_sync_manifest_writes_hash_matching_extract_local_manifest(tmp_path, monkeypatch):
    skill_dir = _write_skill(tmp_path, "wrap-decision", "2.5.0", "publish repo content")

    monkeypatch.setattr(
        "skill_sync.cli.subprocess.run",
        lambda *a, **k: _FakeCompletedProcess(returncode=0),
    )

    update_sync_manifest(tmp_path)

    written = json.loads((tmp_path / "versions.json").read_text())
    assert written["wrap-decision"]["version"] == "2.5.0"
    assert written["wrap-decision"]["hash"] == compute_content_hash(skill_dir)


# 3.4.0-W1-307.5：不可雜湊的 skill 不得靜默略過。
def test_update_sync_manifest_warns_when_skill_hash_unavailable(tmp_path, monkeypatch, capsys):
    _write_skill(tmp_path, "good-skill", "1.0.0", "ok")
    _write_skill(tmp_path, "bad-skill", "1.0.0", "unhashable")
    monkeypatch.setattr(
        "skill_sync.cli.subprocess.run",
        lambda *a, **k: _FakeCompletedProcess(returncode=0),
    )
    real_hash = compute_content_hash
    monkeypatch.setattr(
        "skill_sync.cli.compute_content_hash",
        lambda d: None if d.name == "bad-skill" else real_hash(d),
    )

    update_sync_manifest(tmp_path)

    err = capsys.readouterr().err
    assert "skipped 'bad-skill'" in err
    assert "1 entries but 2 SKILL.md were scanned" in err
    assert "skipped: bad-skill" in err
    written = json.loads((tmp_path / "versions.json").read_text())
    assert set(written) == {"good-skill"}


def test_update_sync_manifest_silent_when_all_skills_hashable(tmp_path, monkeypatch, capsys):
    _write_skill(tmp_path, "good-skill", "1.0.0", "ok")
    monkeypatch.setattr(
        "skill_sync.cli.subprocess.run",
        lambda *a, **k: _FakeCompletedProcess(returncode=0),
    )

    update_sync_manifest(tmp_path)

    assert "versions.json" not in capsys.readouterr().err


# --- Portability check (W3-621) -------------------------------------------------


def _write_portable_skill(root: Path, name: str, skill_md: str, **extra: str) -> Path:
    skill = root / name
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(skill_md)
    for rel, text in extra.items():
        f = skill / (rel.replace("__", "/") + ".md")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    return skill


PORTABLE_FRONTMATTER = """---
name: demo
metadata:
  portable: true
---

# Demo
"""

PLAIN_FRONTMATTER = """---
name: demo
---

# Demo
"""


def test_portable_declaration_read_from_frontmatter(tmp_path):
    skill = _write_portable_skill(tmp_path, "demo", PORTABLE_FRONTMATTER)
    assert _is_portable_declared(skill) is True


def test_missing_declaration_defaults_to_not_portable(tmp_path):
    skill = _write_portable_skill(tmp_path, "demo", PLAIN_FRONTMATTER)
    assert _is_portable_declared(skill) is False


def test_consumer_path_reference_reported_with_line_number(tmp_path):
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER + "\nSee `.claude/pm-rules/tdd-flow.md` for the flow.\n",
    )
    violations = check_portability(skill)
    assert len(violations) == 1
    assert violations[0].kind == "consumer-path"
    assert violations[0].line == 9
    assert ".claude/pm-rules/tdd-flow.md" in violations[0].text


def test_ticket_id_reported(tmp_path):
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER + "\n**Version**: 0.8.0 — refined (1.5.0-W5-009.7)\n",
    )
    violations = check_portability(skill)
    assert [v.kind for v in violations] == ["ticket-id"]
    assert "1.5.0-W5-009" in violations[0].text


def test_bare_ticket_id_reported(tmp_path):
    """裸格式（無版本前綴）ticket ID 亦須被閘門認出，同 kind='ticket-id'。"""
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER + "\n# W8-047 缺陷 1：來源端排除\n",
    )
    violations = check_portability(skill)
    assert [v.kind for v in violations] == ["ticket-id"]
    assert violations[0].text == "W8-047"


def test_full_format_ticket_id_not_double_counted_as_bare(tmp_path):
    """全格式 ID 內嵌的裸格式片段（如 "W5-009"）不得與全格式匹配重複計為
    兩筆違規——同一段文字只應產生一筆。"""
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER + "\n**Version**: 0.8.0 — refined (1.5.0-W5-009.7)\n",
    )
    violations = check_portability(skill)
    assert len(violations) == 1
    assert violations[0].kind == "ticket-id"
    assert "1.5.0-W5-009" in violations[0].text


def test_bare_ticket_id_and_full_format_both_counted_when_distinct(tmp_path):
    """同一行同時出現全格式與不重疊的裸格式 ID 時，兩筆都應計入。"""
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER + "\n見 1.5.0-W5-009 與 W8-047 兩處修復。\n",
    )
    violations = check_portability(skill)
    assert sorted(v.text for v in violations) == ["1.5.0-W5-009", "W8-047"]


def test_bare_ticket_id_respects_allow_marker(tmp_path):
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER
        + "\nW8-047 缺陷已知 (portability-allow: illustrative example)\n",
    )
    assert check_portability(skill) == []


def test_clean_skill_has_no_violations(tmp_path):
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER + "\nSee [rules](./references/rules.md).\n",
        references__rules="# Rules\n",
    )
    assert check_portability(skill) == []


def test_excluded_dirs_are_not_scanned(tmp_path):
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER,
        **{"references__project-integration__map": "`.claude/pm-rules/tdd-flow.md`\n"},
    )
    assert check_portability(skill) == []


def test_relative_skill_internal_reference_is_not_a_violation(tmp_path):
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER + "\nSee `references/principles/x.md` and ./y.md.\n",
    )
    assert check_portability(skill) == []


def test_push_aborts_on_declared_portable_skill_with_violations(tmp_path, monkeypatch, capsys):
    skills = tmp_path / "skills"
    _write_portable_skill(
        skills,
        "demo",
        PORTABLE_FRONTMATTER + "\nSee `.claude/pm-rules/tdd-flow.md`.\n",
    )
    monkeypatch.setattr("skill_sync.cli.get_skills_dir", lambda: skills)
    # 閘門移到 clone 之後，本測試因此會走到 clone 那一行；stub 掉 git 與暫存
    # 目錄，讓中止行為的驗證不依賴網路（其餘斷言不變）。
    scratch = tmp_path / "scratch"
    (scratch / "repo").mkdir(parents=True)
    _stub_fixed_tempdir(monkeypatch, scratch)
    _stub_git_recording(monkeypatch)
    args = argparse.Namespace(name="demo", message=None, force=False, prune=False)

    with pytest.raises(SystemExit) as exc:
        cmd_push(args)

    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "SKILL.md:9" in err
    assert "consumer-path" in err


def test_push_proceeds_for_undeclared_skill_and_reports_only(tmp_path, monkeypatch, capsys):
    skills = tmp_path / "skills"
    skill = _write_portable_skill(
        skills,
        "demo",
        PLAIN_FRONTMATTER + "\nSee `.claude/pm-rules/tdd-flow.md`.\n",
    )
    monkeypatch.setattr("skill_sync.cli.get_skills_dir", lambda: skills)

    # 閘門本身不得中止未宣告 portable 的 skill；clone 之後的行為不在本測試範圍。
    _report_portability(skill, "demo", force=False)

    err = capsys.readouterr().err
    assert "Not declared portable" in err


def test_portability_allow_marker_exempts_its_own_line(tmp_path):
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER
        + "\nSee `.claude/pm-rules/x.md` (portability-allow: bridges to the framework rule).\n"
        + "See `.claude/pm-rules/y.md` without a marker.\n",
    )
    violations = check_portability(skill)
    assert len(violations) == 1
    assert ".claude/pm-rules/y.md" in violations[0].text


def test_broken_link_exempt_marker_also_exempts(tmp_path):
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PORTABLE_FRONTMATTER
        + "\n**Source**: .claude/skills/gone/SKILL.md <!-- broken-link-exempt: 歷史遷移軌跡 -->\n",
    )
    assert check_portability(skill) == []


# --- --force 繞過記錄（0.2.1-W3-635 缺口一） -----------------------------------
#
# --force 繞過閘門先前不留任何記錄，違規來源無從追溯。比照
# ticket_system.lib.precondition 的既有慣例（HOOK_LOGS_DIR env var + JSONL
# append-only），但不引入該模組的 import——skill-sync 是零框架依賴的獨立套件。


def test_write_portability_force_log_appends_jsonl_record(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "hook-logs"))
    violation = PortabilityViolation("SKILL.md", 9, "consumer-path", ".claude/pm-rules/x.md")

    _write_portability_force_log("demo", declared=True, already_shared=False, violations=[violation])

    log_files = list((tmp_path / "hook-logs").glob("*.jsonl"))
    assert len(log_files) == 1
    record = json.loads(log_files[0].read_text().splitlines()[0])
    assert record["skill"] == "demo"
    assert record["declared_portable"] is True
    assert record["violation_count"] == 1
    assert record["violations"][0]["text"] == ".claude/pm-rules/x.md"


def test_write_portability_force_log_appends_not_overwrites(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "hook-logs"))
    v = PortabilityViolation("SKILL.md", 1, "ticket-id", "1.0.0-W1-001")

    _write_portability_force_log("first", declared=True, already_shared=False, violations=[v])
    _write_portability_force_log("second", declared=True, already_shared=False, violations=[v])

    log_files = list((tmp_path / "hook-logs").glob("*.jsonl"))
    lines = log_files[0].read_text().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["skill"] == "first"
    assert json.loads(lines[1])["skill"] == "second"


def test_resolve_hook_logs_dir_honours_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "custom-logs"))
    assert _resolve_hook_logs_dir() == tmp_path / "custom-logs"


def test_resolve_hook_logs_dir_anchors_to_project_root_without_env(
    tmp_path, monkeypatch
):
    """無 HOOK_LOGS_DIR 時應錨定 git toplevel，而非相對於呼叫端 cwd。"""
    import skill_sync.cli as cli_module

    monkeypatch.delenv("HOOK_LOGS_DIR", raising=False)
    monkeypatch.setattr(cli_module, "_resolve_project_root", lambda purpose="": tmp_path)

    assert _resolve_hook_logs_dir() == tmp_path / ".claude" / "hook-logs"


def test_resolve_hook_logs_dir_independent_of_caller_cwd(tmp_path, monkeypatch):
    """從非專案根目錄呼叫（如透過 uv run --directory shim 執行）仍應寫入
    專案根下的正規位置，不落在呼叫端所在的巢狀目錄。"""
    import skill_sync.cli as cli_module

    monkeypatch.delenv("HOOK_LOGS_DIR", raising=False)
    monkeypatch.setattr(cli_module, "_resolve_project_root", lambda purpose="": tmp_path)

    nested_cwd = tmp_path / ".claude" / "skills" / "skill-sync"
    nested_cwd.mkdir(parents=True)
    monkeypatch.chdir(nested_cwd)

    resolved = _resolve_hook_logs_dir()

    assert resolved == tmp_path / ".claude" / "hook-logs"
    assert "skills" not in resolved.relative_to(tmp_path).parts


def test_resolve_project_root_git_success_returns_toplevel(tmp_path, monkeypatch):
    """git 正常時應回傳 toplevel 絕對路徑（實際 git 環境，未 mock subprocess）。"""
    import subprocess

    import skill_sync.cli as cli_module

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, capture_output=True, check=True)
    monkeypatch.chdir(repo)

    assert cli_module._resolve_project_root() == repo


def test_resolve_project_root_falls_back_to_cwd_outside_git_repo(
    tmp_path, monkeypatch, capsys
):
    """非 git 目錄時 fallback 至現行 cwd，並輸出 stderr 警告。"""
    import skill_sync.cli as cli_module

    monkeypatch.chdir(tmp_path)

    result = cli_module._resolve_project_root("custom purpose")

    assert result == tmp_path
    captured = capsys.readouterr()
    assert "Warning" in captured.err
    assert "custom purpose" in captured.err


def test_push_with_force_on_declared_violation_writes_force_log(tmp_path, monkeypatch, capsys):
    """cmd_push --force 繞過已宣告 portable 的違規時，違規清單必須落地到記錄檔。"""
    skills = tmp_path / "skills"
    _write_portable_skill(
        skills,
        "demo",
        PORTABLE_FRONTMATTER + "\nSee `.claude/pm-rules/tdd-flow.md`.\n",
    )
    monkeypatch.setattr("skill_sync.cli.get_skills_dir", lambda: skills)
    log_dir = tmp_path / "hook-logs"
    monkeypatch.setenv("HOOK_LOGS_DIR", str(log_dir))
    args = argparse.Namespace(name="demo", message=None, force=True, prune=False)

    # 只驗證閘門本身（clone 之後的行為不在本測試範圍，同既有的 undeclared 測試）。
    _report_portability(skills / "demo", "demo", force=True)

    err = capsys.readouterr().err
    assert "--force given" in err
    log_files = list(log_dir.glob("*.jsonl"))
    assert len(log_files) == 1
    record = json.loads(log_files[0].read_text().splitlines()[0])
    assert record["skill"] == "demo"
    assert record["violation_count"] == 1


# --- --force 的雙重語意：旁路閘門的痕跡不能只留在 jsonl（0.1.0-W3-038）--------
#
# `--force` 同時控制「跳過互動確認」與「旁路 portability 閘門」兩件事，但
# --help 只寫前者。既有的完整違規列表只印在 stderr；只收集 stdout 的呼叫端
# （管線只轉存 stdout 供事後稽核）在旁路發生時，除了 hook-logs 的 jsonl 外
# 看不到任何痕跡，而後者不是使用者會主動去看的地方。


def test_force_bypass_prints_violation_summary_to_stdout(tmp_path, monkeypatch, capsys):
    skills = tmp_path / "skills"
    _write_portable_skill(
        skills,
        "demo",
        PORTABLE_FRONTMATTER + "\nSee `.claude/pm-rules/tdd-flow.md`.\n",
    )
    monkeypatch.setattr("skill_sync.cli.get_skills_dir", lambda: skills)
    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "hook-logs"))

    _report_portability(skills / "demo", "demo", force=True)

    out = capsys.readouterr().out
    assert "demo" in out
    assert "SKILL.md:9" in out
    assert "consumer-path" in out


def test_force_bypass_stdout_summary_truncates_like_stderr(tmp_path, monkeypatch, capsys):
    """stdout 摘要與 stderr 共用同一份截斷邏輯（前 20 筆 + `... and N more`），
    不是各自維護一份會漂移的格式。"""
    skills = tmp_path / "skills"
    many_refs = "\n".join(f"See `.claude/pm-rules/x{i}.md`." for i in range(25))
    _write_portable_skill(skills, "demo", PORTABLE_FRONTMATTER + "\n" + many_refs + "\n")
    monkeypatch.setattr("skill_sync.cli.get_skills_dir", lambda: skills)
    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "hook-logs"))

    _report_portability(skills / "demo", "demo", force=True)

    out = capsys.readouterr().out
    assert "... and 5 more" in out


def test_push_force_help_text_covers_portability_bypass(capsys):
    """--help 文字須涵蓋 --force 的全部語意，不只跳過確認。"""
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(["push", "--help"])

    out = capsys.readouterr().out
    assert "portability" in out.lower()


# --- 已跨 consumer 使用但未宣告 portable（0.2.1-W3-635 缺口二） ----------------
#
# 未宣告 portable 但已存在於發佈庫的 skill，代表它已經在被跨
# consumer 散布，閘門先前對它只印一行計數。已存在於發佈庫是可從
# versions.json 取得的結構性事實，不是新猜測——凡是 versions.json
# 收錄的 skill 名稱，定義上就是已經在被多個 consumer 拉取的 skill。
#
# 判斷標準來源改吃呼叫端已 clone 好的工作目錄（不再自行向遠端取），故以下測試
# 佈置的是一個含 versions.json 的目錄，不再 monkeypatch fetch_remote_manifest。


def _write_cloned_repo(root: Path, manifest: dict | None) -> Path:
    """佈置一個「已 clone 好的發佈庫工作目錄」：manifest 為 None 時不寫
    versions.json，用來涵蓋遠端根本沒有這份檔案的情況。"""
    repo = root / "cloned-repo"
    repo.mkdir(parents=True, exist_ok=True)
    if manifest is not None:
        (repo / "versions.json").write_text(json.dumps(manifest), encoding="utf-8")
    return repo


def test_skill_exists_in_publish_repo_true_when_manifest_has_name(tmp_path):
    repo = _write_cloned_repo(tmp_path, {"demo": {"hash": "abc"}})
    assert _skill_exists_in_publish_repo("demo", repo) is True


def test_skill_exists_in_publish_repo_false_when_name_absent(tmp_path):
    repo = _write_cloned_repo(tmp_path, {"other": {}})
    assert _skill_exists_in_publish_repo("demo", repo) is False


def test_skill_exists_in_publish_repo_fails_open_when_versions_json_absent(tmp_path):
    """讀不到 versions.json 時回傳 False（fail open）：本函式只附加一行提示，
    讀取失敗不該連帶讓 push 卡住或誤判未跨 consumer 使用的 skill。"""
    repo = _write_cloned_repo(tmp_path, None)
    assert _skill_exists_in_publish_repo("demo", repo) is False


def test_skill_exists_in_publish_repo_fails_open_on_malformed_versions_json(tmp_path):
    """壞掉的 versions.json 與缺檔同樣 fail open，不讓提示查詢拖垮整次 push。"""
    repo = _write_cloned_repo(tmp_path, None)
    (repo / "versions.json").write_text("{not json", encoding="utf-8")
    assert _skill_exists_in_publish_repo("demo", repo) is False


def test_report_portability_without_repo_dir_keeps_report_only_behavior(tmp_path, monkeypatch, capsys):
    """向後相容：未傳 repo_dir（如只做本地檢查的呼叫端）維持原「未宣告只報告」
    行為，不讀任何遠端內容。"""
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PLAIN_FRONTMATTER + "\nSee `.claude/pm-rules/tdd-flow.md`.\n",
    )

    _report_portability(skill, "demo", force=False)

    err = capsys.readouterr().err
    assert "Not declared portable" in err


def test_report_portability_notes_but_does_not_abort_when_already_in_publish_repo(
    tmp_path, monkeypatch, capsys
):
    """未宣告 portable，repo_dir 查得到它已在發佈庫：只多印一行建議，
    不中止、不升級嚴重度。

    修正記錄：初版曾以「存在於發佈庫」升級為中止，PM 驗收時指出這是過度
    推論——發佈庫只是散佈通道，一個 skill 在裡面只代表曾被 push 過，不
    代表任何其他 consumer 真的安裝了它（實測：發佈庫 64 個 skill 中，一線
    消費專案僅裝 23 個；doc/ticket/worktree 等框架專屬工具全在發佈庫但
    該專案一個都沒裝）。據此中止會誤擋大量未共用的框架工具 push，且反轉
    「未宣告者高命中率、故只報告不阻擋」的既有設計取捨。改為僅提示。
    """
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PLAIN_FRONTMATTER + "\nSee `.claude/pm-rules/tdd-flow.md`.\n",
    )
    repo = _write_cloned_repo(tmp_path, {"demo": {"hash": "abc"}})

    _report_portability(skill, "demo", force=False, repo_dir=repo)

    err = capsys.readouterr().err
    assert "Not declared portable" in err
    assert "publish repo" in err.lower()
    assert "declare metadata.portable" in err


def test_report_portability_no_escalation_when_not_in_publish_repo(tmp_path, monkeypatch, capsys):
    """repo_dir 有傳，但這個 skill 名稱不在發佈庫 manifest：維持報告only，不中止。"""
    skill = _write_portable_skill(
        tmp_path,
        "demo",
        PLAIN_FRONTMATTER + "\nSee `.claude/pm-rules/tdd-flow.md`.\n",
    )
    repo = _write_cloned_repo(tmp_path, {})

    _report_portability(skill, "demo", force=False, repo_dir=repo)

    err = capsys.readouterr().err
    assert "Not declared portable" in err


def test_framework_only_skills_in_publish_repo_never_abort_push(tmp_path, monkeypatch, capsys):
    """框架專屬工具（全都在發佈庫但目標 consumer 未安裝）不得被本閘門
    誤擋——即使它們的違規數量很高（doc/continuous-learning/broken-link-check
    等實測命中數十處）。"""
    framework_only_names = [
        "doc", "ticket", "worktree", "continuous-learning", "broken-link-check",
    ]
    repo = _write_cloned_repo(tmp_path, {n: {"hash": "x"} for n in framework_only_names})

    for name in framework_only_names:
        skill = _write_portable_skill(
            tmp_path,
            name,
            PLAIN_FRONTMATTER
            + "\n".join(
                f"See `.claude/pm-rules/rule-{i}.md`." for i in range(5)
            ),
        )
        _report_portability(skill, name, force=False, repo_dir=repo)
        capsys.readouterr()  # 每輪清空，只確認不拋 SystemExit


# --- .py 敘述性文字掃描（docstring / # 註解，0.2.1-W3-635 缺口三） -------------
#
# 掃描先前只吃 .md，hook/scripts 的 docstring 與註解不在範圍。實測 tdd、
# wrap-decision 兩個已宣告 metadata.portable: true 的 skill，其 hooks/scripts
# 內確有以自然語言描述 .claude/ 路徑的註解行，完全未被閘門捕捉。改用 ast 精確
# 定位 docstring（不誤判一般字串字面值）+ 簡化的 # 註解擷取，範圍限縮於「敘述性
# 文字」而非全部程式碼——一般程式碼的路徑常是真實執行期依賴（如 sys.path
# 操作），全掃會招致大量誤判。


def _write_python_file(skill_dir: Path, rel: str, content: str) -> Path:
    f = skill_dir / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(content)
    return f


def test_extract_python_narrative_text_finds_module_docstring():
    source = '"""模組說明，引用 .claude/pm-rules/tdd-flow.md。"""\n\nx = 1\n'
    entries = _extract_python_narrative_text(source)
    assert any(".claude/pm-rules/tdd-flow.md" in text for _, text in entries)


def test_extract_python_narrative_text_finds_function_docstring():
    source = (
        "def foo():\n"
        '    """參考 .claude/pm-rules/tdd-flow.md 的流程。"""\n'
        "    return 1\n"
    )
    entries = _extract_python_narrative_text(source)
    assert any(".claude/pm-rules/tdd-flow.md" in text for _, text in entries)


def test_extract_python_narrative_text_finds_hash_comment():
    source = "x = 1  # 見 .claude/pm-rules/tdd-flow.md\n"
    entries = _extract_python_narrative_text(source)
    assert any(".claude/pm-rules/tdd-flow.md" in text for _, text in entries)


def test_extract_python_narrative_text_ignores_plain_code_without_comment():
    """一般程式碼的字串字面值（無 # 註解、非 docstring）不視為敘述性文字。"""
    source = 'path = ".claude/lib/foo.py"\n'
    entries = _extract_python_narrative_text(source)
    assert entries == []


def test_extract_python_narrative_text_tolerates_syntax_error():
    """語法有誤的 .py 不得讓掃描整體中斷；退化為僅擷取 # 註解。"""
    source = "def broken(:\n    # 見 .claude/pm-rules/tdd-flow.md\n"
    entries = _extract_python_narrative_text(source)
    assert any(".claude/pm-rules/tdd-flow.md" in text for _, text in entries)


def test_scan_line_for_violations_respects_allow_marker():
    assert _scan_line_for_violations(
        "x.py", 1, ".claude/pm-rules/x.md (portability-allow: bridge)"
    ) == []


def test_scan_line_for_violations_bare_ticket_id():
    violations = _scan_line_for_violations("x.py", 1, "見 W8-047 修復")
    assert [(v.kind, v.text) for v in violations] == [("ticket-id", "W8-047")]


def test_scan_line_for_violations_full_format_excludes_embedded_bare_span():
    violations = _scan_line_for_violations("x.py", 1, "見 1.5.0-W5-009 修復")
    assert [(v.kind, v.text) for v in violations] == [("ticket-id", "1.5.0-W5-009")]


def test_check_portability_detects_violation_in_python_docstring(tmp_path):
    skill = _write_portable_skill(tmp_path, "demo", PORTABLE_FRONTMATTER)
    _write_python_file(
        skill, "hooks/example-hook.py",
        '"""說明：見 .claude/pm-rules/tdd-flow.md。"""\n',
    )

    violations = check_portability(skill)

    assert len(violations) == 1
    assert violations[0].file == "hooks/example-hook.py"
    assert violations[0].kind == "consumer-path"


def test_check_portability_detects_ticket_id_in_python_comment(tmp_path):
    skill = _write_portable_skill(tmp_path, "demo", PORTABLE_FRONTMATTER)
    _write_python_file(
        skill, "scripts/run.py",
        "x = 1  # 修正於 1.5.0-W5-009.7\n",
    )

    violations = check_portability(skill)

    assert [v.kind for v in violations] == ["ticket-id"]


def test_check_portability_python_file_with_no_narrative_violation_is_clean(tmp_path):
    skill = _write_portable_skill(tmp_path, "demo", PORTABLE_FRONTMATTER)
    _write_python_file(
        skill, "scripts/run.py",
        'path = ".claude/lib/foo.py"\n\ndef run():\n    return path\n',
    )

    assert check_portability(skill) == []


# --- 三個版號住址一致性（0.2.1-W3-1316） --------------------------------------
#
# 這個 skill 的版號寫在三個地方：CHANGELOG.md 的首個 `**Version**:` 條目、
# SKILL.md frontmatter 的 metadata.version、pyproject.toml 的 project.version。
# 三處各由不同動機的變更去動（寫版本紀錄 / 改 skill 說明 / 動打包設定），沒有任何
# 機制檢查它們是否一致：既有的 stale-version 閘門只比對 SKILL.md 版號與內容雜湊，
# 對另外兩處完全無感。實際後果同一天發生兩次——pyproject.toml 停在 1.0.0 而
# CHANGELOG 已到 1.18.0；三次 bump 之後 SKILL.md 停在 1.18.0 而 CHANGELOG 已到
# 1.21.0。規則層寫「記得三處都要改」對這類漏動無效，改由測試承擔。
#
# uv.lock 是第四處出現版號的地方，刻意不納入：它由 uv 依 pyproject.toml 自動重算，
# 不是人工維護的住址，跑任何 uv 指令就會自我校正，納入只會製造與工具搶著寫同一個
# 值的假紅燈。

_SKILL_ROOT = Path(__file__).resolve().parents[1]


def _changelog_leading_version(changelog: Path) -> str | None:
    """取 CHANGELOG 最上方（最新）的 `**Version**:` 版號。

    取第一個命中：本檔慣例是新到舊排列，首個條目即當前版本。
    只取 semver，日期尾綴不計入。
    """
    matched = _VERSION_LINE_RE.search(changelog.read_text(encoding="utf-8"))
    return matched.group(1) if matched else None


def _pyproject_version(pyproject: Path) -> str | None:
    """取 pyproject.toml 的 `project.version`。

    優先用 tomllib（3.11+）；本套件 requires-python 為 >=3.9，在更舊的直譯器上
    改用限定於 `[project]` 區段的正則。不用 pytest.skip 處理舊版：跳過會讓這道
    檢查在那些直譯器上無聲消失，而它要防的正是無聲漂移。
    """
    text = pyproject.read_text(encoding="utf-8")
    try:
        import tomllib
    except ModuleNotFoundError:
        section = text.split("[project]", 1)[-1].split("\n[", 1)[0]
        matched = re.search(r'^version\s*=\s*"([^"]+)"', section, re.MULTILINE)
        return matched.group(1) if matched else None
    return tomllib.loads(text).get("project", {}).get("version")


def _assert_version_addresses_agree(root: Path) -> None:
    changelog = _changelog_leading_version(root / "CHANGELOG.md")
    skill_md = _extract_single_version(root / "SKILL.md")
    pyproject = _pyproject_version(root / "pyproject.toml")

    assert changelog is not None, "CHANGELOG.md 讀不到任何 **Version**: 條目"
    assert skill_md is not None, "SKILL.md frontmatter 讀不到 metadata.version"
    assert pyproject is not None, "pyproject.toml 讀不到 project.version"
    assert changelog == skill_md == pyproject, (
        "三個版號住址不一致，bump 時三處必須一起動：\n"
        f"  CHANGELOG.md 首個條目      : {changelog}\n"
        f"  SKILL.md metadata.version : {skill_md}\n"
        f"  pyproject.toml version    : {pyproject}"
    )


def test_three_version_addresses_agree():
    """CHANGELOG 首個條目、SKILL.md metadata.version、pyproject.toml 三處版號必須相等。"""
    _assert_version_addresses_agree(_SKILL_ROOT)


def _write_version_addresses(root: Path, changelog_entry: str, version: str) -> None:
    (root / "CHANGELOG.md").write_text(
        f"# demo\n\n**Version**: {changelog_entry}\n", encoding="utf-8"
    )
    (root / "SKILL.md").write_text(
        f"---\nname: demo\nmetadata:\n  version: {version}\n---\n\n# demo\n",
        encoding="utf-8",
    )
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "demo"\nversion = "{version}"\n', encoding="utf-8"
    )


@pytest.mark.parametrize(
    "changelog_entry",
    ["9.9.9（2026-12-26）— x", "9.9.9 — x"],
    ids=["dated", "undated"],
)
def test_version_addresses_agree_with_or_without_date_suffix(tmp_path, changelog_entry):
    _write_version_addresses(tmp_path, changelog_entry, "9.9.9")

    _assert_version_addresses_agree(tmp_path)


def test_version_addresses_disagree_with_date_suffix(tmp_path):
    _write_version_addresses(tmp_path, "9.9.8（2026-12-26）— x", "9.9.9")

    # 先驗讀出值：讀取式把日期併入版號時同樣會紅，只驗拋錯分不出原因。
    assert _changelog_leading_version(tmp_path / "CHANGELOG.md") == "9.9.8"
    with pytest.raises(AssertionError, match="三個版號住址不一致"):
        _assert_version_addresses_agree(tmp_path)


def test_version_address_readers_extract_each_address(tmp_path):
    """三個讀取器各自從自己的檔案格式取出版號。

    與上面那個對真實檔案的斷言分開：真實三處相等時，上面的測試恆綠，無法分辨
    「三處真的相等」與「三個讀取器都回傳 None 而 None == None == None」。這裡用
    刻意互異的合成值釘住每個讀取器讀的是哪一處。
    """
    (tmp_path / "CHANGELOG.md").write_text(
        "# skill-sync 版本紀錄\n\n說明段落，不含版號條目。\n\n"
        "**Version**: 9.9.9 — 最新條目\n\n"
        "**Version**: 9.8.0 — 較舊條目\n",
        encoding="utf-8",
    )
    (tmp_path / "SKILL.md").write_text(
        "---\nname: demo\nmetadata:\n  version: 8.8.8\n---\n\n# demo\n",
        encoding="utf-8",
    )
    (tmp_path / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\n\n'
        '[project]\nname = "demo"\nversion = "7.7.7"\n',
        encoding="utf-8",
    )

    assert _changelog_leading_version(tmp_path / "CHANGELOG.md") == "9.9.9"
    assert _extract_single_version(tmp_path / "SKILL.md") == "8.8.8"
    assert _pyproject_version(tmp_path / "pyproject.toml") == "7.7.7"


# --- 本地已刪、發佈庫仍有：建議 push --prune 而非 pull -----------------------
#
# push 預設保留遠端多出的檔，push 後同步基準 = 本地雜湊，遠端雜湊因多出的檔而
# 不同，三方比對判成 "pull"。照建議 pull 會把本地刻意刪掉的檔拉回來。


def _commit_all(repo: Path, message: str) -> None:
    _git(["add", "-A"], cwd=repo)
    _git(["commit", "-q", "-m", message], cwd=repo)


def _push_demo(cli_module, monkeypatch, skills_dir: Path, message: str) -> None:
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)
    cli_module.cmd_push(
        argparse.Namespace(name="demo-skill", message=message, force=True, prune=False)
    )


def test_status_report_suggests_push_prune_when_remote_extra_was_deleted_locally(
    tmp_path, monkeypatch
):
    """本地 git 歷史刪除過、發佈庫仍有的檔：報告建議 push --prune（修正前為 pull）。"""
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    jia = tmp_path / "jia"
    _init_consumer(jia)
    skills = jia / ".claude" / "skills"
    monkeypatch.setenv("SKILL_SYNC_REPO", str(bare))
    import skill_sync.cli as cli_module

    _write_skill_with_frontmatter_version(skills, "demo-skill", "1.0.0", "body")
    (skills / "demo-skill" / "extra.md").write_text("extra\n")
    _commit_all(jia, "add extra")
    _push_demo(cli_module, monkeypatch, skills, "v1")

    (skills / "demo-skill" / "extra.md").unlink()
    _write_skill_with_frontmatter_version(skills, "demo-skill", "1.1.0", "body v2")
    _commit_all(jia, "delete extra")
    _push_demo(cli_module, monkeypatch, skills, "v1 without extra")  # 不 prune：遠端保留 extra.md

    status = cli_module.sync_status_report(skills)

    assert len(status.diverged) == 1
    entry = status.diverged[0]
    assert entry.direction == "push_prune"
    assert entry.push_prune_command == "skill-sync push demo-skill --prune"


def test_status_report_still_suggests_pull_when_remote_added_new_file(
    tmp_path, monkeypatch
):
    """E1 對照：遠端多出的檔本地從未有過 -> 仍是 pull。與上一測試同結構，
    唯一差異是該檔不在本地 git 刪除歷史中，兩者產物必須不同。"""
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    jia = tmp_path / "jia"
    yi = tmp_path / "yi"
    _init_consumer(jia)
    _init_consumer(yi)
    jia_skills = jia / ".claude" / "skills"
    yi_skills = yi / ".claude" / "skills"
    monkeypatch.setenv("SKILL_SYNC_REPO", str(bare))
    import skill_sync.cli as cli_module

    _write_skill_with_frontmatter_version(jia_skills, "demo-skill", "1.0.0", "body")
    _commit_all(jia, "v1")
    _push_demo(cli_module, monkeypatch, jia_skills, "v1")

    _write_skill_with_frontmatter_version(yi_skills, "demo-skill", "1.0.0", "body")
    (yi_skills / "demo-skill" / "new.md").write_text("new\n")
    _push_demo(cli_module, monkeypatch, yi_skills, "yi adds new.md")

    status = cli_module.sync_status_report(jia_skills)

    assert len(status.diverged) == 1
    assert status.diverged[0].direction == "pull"


def test_status_report_falls_back_to_pull_and_logs_when_history_unreadable(
    tmp_path, monkeypatch, capsys
):
    """判斷失敗（歷史查詢拋例外）：退回現行行為 pull，並寫 stderr 日誌。"""
    bare = tmp_path / "bare.git"
    _init_bare_with_head(bare)
    jia = tmp_path / "jia"
    _init_consumer(jia)
    skills = jia / ".claude" / "skills"
    monkeypatch.setenv("SKILL_SYNC_REPO", str(bare))
    import skill_sync.cli as cli_module

    _write_skill_with_frontmatter_version(skills, "demo-skill", "1.0.0", "body")
    (skills / "demo-skill" / "extra.md").write_text("extra\n")
    _push_demo(cli_module, monkeypatch, skills, "v1")
    (skills / "demo-skill" / "extra.md").unlink()
    _write_skill_with_frontmatter_version(skills, "demo-skill", "1.1.0", "body v2")
    _push_demo(cli_module, monkeypatch, skills, "v1 without extra")

    def boom(*_a, **_k):
        raise OSError("git unavailable")

    monkeypatch.setattr(cli_module, "_deleted_in_local_history", boom)
    status = cli_module.sync_status_report(skills)

    assert status.diverged[0].direction == "pull"
    assert "demo-skill" in capsys.readouterr().err
