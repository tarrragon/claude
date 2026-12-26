#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest"]
# ///
"""Tests for style_checker project calibration.

執行：uv run --no-project --with pytest pytest .claude/skills/dart-style-guardian/tests/test_style_checker.py
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from style_checker import (  # noqa: E402
    DEFAULT_EXEMPT_MARKERS,
    StyleConfig,
    build_exempt_pattern,
    build_exception_patterns,
    build_pattern_groups,
    load_config,
    scan_file,
)


CONFIG = {
    "tokens": {
        "color": "AppPalette",
        "spacing": "AppSpacing",
        "font_size": "AppTypography",
        "border_radius": "AppRadius",
    },
    "i18n": {
        "accessor": "AppLocalizations.of(context).keyName",
        "compliance_pattern": r"AppLocalizations\.of\(",
    },
    "exempt_markers": ["magic-exempt", "i18n-exempt"],
}


def make_project(
    tmp_path: Path, config: dict | None = CONFIG, subdir: str = "project-integration"
) -> Path:
    """Build a minimal project tree, optionally carrying a calibration file."""
    root = tmp_path / "proj"
    (root / ".claude" / subdir).mkdir(parents=True)
    (root / "lib").mkdir()
    if config is not None:
        (root / ".claude" / subdir / "dart-style-guardian.json").write_text(
            json.dumps(config), encoding="utf-8"
        )
    return root


def write_dart(root: Path, body: str, name: str = "probe.dart") -> Path:
    path = root / "lib" / name
    path.write_text(body, encoding="utf-8")
    return path


class TestConfigLoading:
    def test_reads_project_calibration(self, tmp_path):
        root = make_project(tmp_path)
        cfg = load_config(root / "lib")
        assert cfg.tokens["color"] == "AppPalette"
        assert cfg.i18n_accessor == "AppLocalizations.of(context).keyName"
        assert cfg.loaded_from is not None

    def test_missing_config_falls_back_to_neutral_defaults(self, tmp_path, capsys):
        root = make_project(tmp_path, config=None)
        cfg = load_config(root / "lib")
        assert cfg.tokens["color"] is None
        assert "未找到" in capsys.readouterr().err

    def test_malformed_config_falls_back_with_notice(self, tmp_path, capsys):
        root = make_project(tmp_path, config=None)
        (root / ".claude" / "project-integration" / "dart-style-guardian.json").write_text(
            "{ not json", encoding="utf-8"
        )
        cfg = load_config(root / "lib")
        assert cfg.tokens["color"] is None
        assert "失敗" in capsys.readouterr().err

    def test_legacy_location_used_with_migration_notice(self, tmp_path, capsys):
        root = make_project(tmp_path, subdir="config")
        cfg = load_config(root / "lib")
        err = capsys.readouterr().err
        assert cfg.tokens["color"] == "AppPalette"
        assert ".claude/config/dart-style-guardian.json" in err
        assert ".claude/project-integration/dart-style-guardian.json" in err

    def test_new_location_wins_over_legacy_without_notice(self, tmp_path, capsys):
        root = make_project(tmp_path, subdir="config", config={"tokens": {"color": "Old"}})
        new = root / ".claude" / "project-integration"
        new.mkdir()
        (new / "dart-style-guardian.json").write_text(json.dumps(CONFIG), encoding="utf-8")
        cfg = load_config(root / "lib")
        assert cfg.tokens["color"] == "AppPalette"
        assert "遷移" not in capsys.readouterr().err


class TestSuggestionVocabulary:
    def test_suggestions_name_configured_tokens(self, tmp_path):
        cfg = load_config(make_project(tmp_path) / "lib")
        groups = build_pattern_groups(cfg)
        assert "AppPalette" in groups["Color"][0][1]
        assert "AppSpacing" in groups["SizedBox"][0][1]
        assert "AppTypography" in groups["FontSize"][0][1]
        assert "AppRadius" in groups["BorderRadius"][0][1]

    def test_neutral_defaults_do_not_name_any_class(self, tmp_path):
        cfg = load_config(make_project(tmp_path, config=None) / "lib")
        suggestions = [s for group in build_pattern_groups(cfg).values() for _, s in group]
        joined = " ".join(suggestions)
        for foreign in ("UIColors", "UISpacing", "UIFontSizes", "UIBorderRadius", "AppPalette"):
            assert foreign not in joined

    def test_configured_tokens_count_as_compliant(self, tmp_path):
        cfg = load_config(make_project(tmp_path) / "lib")
        patterns = build_exception_patterns(cfg)
        assert any("AppPalette" in p for p in patterns)


class TestDetection:
    def test_reports_violations_with_project_vocabulary(self, tmp_path):
        root = make_project(tmp_path)
        path = write_dart(
            root,
            "Text('硬編碼', style: TextStyle(fontSize: 14, color: Colors.blue));\n",
        )
        result = scan_file(path, load_config(root / "lib"))
        categories = {v.category for v in result.violations}
        assert {"Color", "FontSize", "i18n"} <= categories
        assert any("AppPalette" in v.suggestion for v in result.violations)

    @pytest.mark.parametrize("marker", ["magic-exempt", "i18n-exempt"])
    def test_marked_lines_are_exempt_not_violations(self, tmp_path, marker):
        root = make_project(tmp_path)
        path = write_dart(
            root,
            f"const SizedBox(height: 7); // {marker}: 探針\n",
        )
        result = scan_file(path, load_config(root / "lib"))
        assert result.violations == []
        assert result.exempt_count == 1

    def test_exemptions_are_counted_not_silently_dropped(self, tmp_path):
        """豁免必須留下計數：靜默略過的行與掃描器看不見的行無法區分。"""
        root = make_project(tmp_path)
        path = write_dart(
            root,
            "const SizedBox(height: 7); // magic-exempt: 探針\n"
            "const SizedBox(height: 9);\n",
        )
        result = scan_file(path, load_config(root / "lib"))
        assert len(result.violations) == 1
        assert result.exempt_count == 1

    @pytest.mark.parametrize("marker", DEFAULT_EXEMPT_MARKERS)
    def test_default_markers_exempt_color_without_calibration(self, tmp_path, marker):
        root = make_project(tmp_path, config=None)
        path = write_dart(root, f"final c = Color(0xFF112233); // {marker}: 色票定義\n")
        result = scan_file(path, load_config(root / "lib"))
        assert result.violations == []
        assert result.exempt_count == 1

    @pytest.mark.parametrize("comment", ["", " // 色票定義", " // color"])
    def test_unmarked_color_still_reported_without_calibration(self, tmp_path, comment):
        """E2 正向對照：沒有豁免標記的裸色碼必須照報"""
        root = make_project(tmp_path, config=None)
        path = write_dart(root, f"final c = Color(0xFF112233);{comment}\n")
        result = scan_file(path, load_config(root / "lib"))
        assert [v.category for v in result.violations] == ["Color"]
        assert result.exempt_count == 0

    def test_unconfigured_marker_does_not_exempt(self, tmp_path):
        root = make_project(tmp_path, config={**CONFIG, "exempt_markers": ["only-this"]})
        path = write_dart(
            root,
            "const SizedBox(height: 7); // magic-exempt: 未列入設定\n",
        )
        result = scan_file(path, load_config(root / "lib"))
        assert len(result.violations) == 1
        assert result.exempt_count == 0


def _i18n_hit(tmp_path, literal: str) -> bool:
    root = make_project(tmp_path)
    path = write_dart(root, f"Text('{literal}');\n")
    result = scan_file(path, load_config(root / "lib"))
    return any(v.category == "i18n" for v in result.violations)


class TestI18nUppercaseLeadingText:
    """常數排除須整串錨定：大寫開頭的 UI 文字不可因首字大寫而放行"""

    @pytest.mark.parametrize("literal", ["Save", "Hello world", "Sign In"])
    def test_uppercase_leading_ui_text_is_reported(self, tmp_path, literal):
        """E2 正向對照：改前這些輸入全數放行"""
        assert _i18n_hit(tmp_path, literal)

    @pytest.mark.parametrize("literal", ["API_KEY", "OK", "https://example.com", "v1.2"])
    def test_constant_url_and_version_forms_stay_exempt(self, tmp_path, literal):
        """全大寫常數形態（含刻意保留的 OK 這類全大寫短字）、網址、版本號維持放行"""
        assert not _i18n_hit(tmp_path, literal)

    def test_lowercase_ui_text_still_reported(self, tmp_path):
        assert _i18n_hit(tmp_path, "hello world")


class TestExemptPatternConstruction:
    def test_returns_none_when_no_markers_configured(self):
        assert build_exempt_pattern(StyleConfig(exempt_markers=[])) is None

    def test_markers_are_escaped(self):
        pattern = build_exempt_pattern(StyleConfig(exempt_markers=["a.b"]))
        assert pattern == r"a\.b"


COLOR_LINE = "final c = Color(0xFF112233);\n"


def _scan_with_raw_config(tmp_path, raw: bytes, body: str = COLOR_LINE):
    """校準檔以原始位元組寫入，走 load_config 的正式讀檔路徑。"""
    root = make_project(tmp_path, config=None)
    (root / ".claude" / "project-integration" / "dart-style-guardian.json").write_bytes(raw)
    return scan_file(write_dart(root, body))


def _scan_with_config(tmp_path, config, body: str = COLOR_LINE):
    return _scan_with_raw_config(tmp_path, json.dumps(config).encode("utf-8"), body)


class TestInvalidCalibration:
    """型別不符的欄位用預設值並在 stderr 指名，不得放行違規或拋例外。"""

    def test_string_exempt_markers_does_not_exempt_per_character(self, tmp_path, capsys):
        result = _scan_with_config(tmp_path, {"exempt_markers": "a/"})
        assert [v.category for v in result.violations] == ["Color"]
        assert result.exempt_count == 0
        assert "exempt_markers" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "config,named",
        [
            ({"exempt_markers": 5}, "exempt_markers"),
            ({"exempt_markers": [1]}, "exempt_markers"),
            ({"exempt_markers": ["magic-exempt", 1]}, "exempt_markers"),
            ({"exempt_markers": [" "]}, "exempt_markers"),
            ({"exempt_markers": [""]}, "exempt_markers"),
            ([], "頂層不是物件"),
            ({"tokens": "x"}, "tokens"),
            ({"tokens": {"spacing": 5}}, "tokens.spacing"),
            ({"i18n": []}, "i18n"),
            ({"i18n": {"accessor": 5}}, "i18n.accessor"),
            ({"i18n": {"compliance_pattern": "("}}, "i18n.compliance_pattern"),
            ({"i18n": {"compliance_pattern": " "}}, "i18n.compliance_pattern"),
            ({"i18n": {"compliance_pattern": 5}}, "i18n.compliance_pattern"),
        ],
    )
    def test_invalid_field_uses_default_and_names_it(self, tmp_path, capsys, config, named):
        result = _scan_with_config(tmp_path, config)
        assert [v.category for v in result.violations] == ["Color"]
        assert named in capsys.readouterr().err

    def test_non_utf8_file_falls_back_with_notice(self, tmp_path, capsys):
        result = _scan_with_raw_config(tmp_path, b"\xff\xfe\x00")
        assert [v.category for v in result.violations] == ["Color"]
        assert "失敗" in capsys.readouterr().err

    def test_invalid_token_key_keeps_the_valid_ones(self, tmp_path):
        root = make_project(
            tmp_path, config={"tokens": {"color": "AppPalette", "spacing": 5}}
        )
        cfg = load_config(root / "lib")
        assert cfg.tokens == {
            "color": "AppPalette", "spacing": None,
            "font_size": None, "border_radius": None,
        }

    @pytest.mark.parametrize(
        "config",
        [
            {"i18n": {"compliance_pattern": ""}},
            {"i18n": {"accessor": ""}},
            {"exempt_markers": ""},
            {"tokens": ""},
            {"tokens": None, "i18n": None, "exempt_markers": None},
        ],
    )
    def test_empty_or_null_field_uses_default_silently(self, tmp_path, capsys, config):
        result = _scan_with_config(tmp_path, config)
        assert [v.category for v in result.violations] == ["Color"]
        assert capsys.readouterr().err == ""


class TestEmptyExemptMarkers:
    MARKED = "final c = Color(0xFF112233); // magic-exempt: 色票\n"

    def test_empty_list_disables_exemption(self, tmp_path):
        result = _scan_with_config(tmp_path, {"exempt_markers": []}, self.MARKED)
        assert [v.category for v in result.violations] == ["Color"]
        assert result.exempt_count == 0

    def test_omitted_field_exempts_the_same_line(self, tmp_path):
        result = _scan_with_config(tmp_path, {}, self.MARKED)
        assert result.violations == []
        assert result.exempt_count == 1


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
