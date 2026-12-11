"""3.9.0-W1-409: complete 執行期重判 Phase 4 證據與 ANA multi_view_status（只警告）。

E1 對照：同一 fixture「缺證據」出現警告、「已補寫」不出現。
"""

from ticket_system.commands.lifecycle import _print_runtime_review_warnings

IMP_NO_EVIDENCE = "## Solution\n\n只有實作摘要，沒有審查。\n"
IMP_WITH_EVIDENCE = (
    "## Solution\n\nPhase 4 審查豁免：單行修正且無邏輯分支：僅調整字串常數\n"
)
ANA_NO_MV = "## Solution\n\n結論：採方案 A。\n"
ANA_WITH_MV = (
    "## Solution\n\nmulti_view_status: skipped\n"
    "reason:單一視角即可判定，無需多視角\n"
)


def _run(capsys, ticket_type, body):
    _print_runtime_review_warnings({"id": "T-1", "type": ticket_type, "_body": body})
    return capsys.readouterr().out


def test_imp_without_phase4_evidence_warns(capsys):
    out = _run(capsys, "IMP", IMP_NO_EVIDENCE)
    assert "Phase 4" in out
    assert "執行期僅警告，不阻擋" in out


def test_imp_with_phase4_exemption_silent(capsys):
    assert "Phase 4" not in _run(capsys, "IMP", IMP_WITH_EVIDENCE)


def test_ana_without_multi_view_status_warns(capsys):
    assert "multi_view_status" in _run(capsys, "ANA", ANA_NO_MV)


def test_ana_with_multi_view_status_silent(capsys):
    assert "multi_view_status" not in _run(capsys, "ANA", ANA_WITH_MV)


def test_doc_type_silent(capsys):
    assert _run(capsys, "DOC", ANA_NO_MV) == ""
