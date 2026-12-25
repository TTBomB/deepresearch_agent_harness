from types import SimpleNamespace

import pytest

from deepresearch_agent.agents.multi_agent.core.retrieval_result import RetrievalMetadata, RetrievalResult
from deepresearch_agent.harness.contracts import ContractEvaluator, SourceMode
from deepresearch_agent.harness.run_context import RunContext
from deepresearch_agent.harness.report_safety import add_inline_citations, citation_evidence_ids, has_internal_material, sanitize_report
from deepresearch_agent.harness.verifiers.deterministic import DeterministicVerifiers


def evidence(evidence_id: str, source_id: str = "doc-1") -> dict:
    return {
        "evidence_id": evidence_id,
        "source_mode": "graphrag",
        "source_id": source_id,
        "metadata_json": "{}",
    }


def test_sanitize_report_removes_reasoning_and_internal_contract() -> None:
    raw = "<think># SYSTEM CONTRACT\nsecret\n</think>\n# 深度研究报告\n\n可见结论。"
    cleaned = sanitize_report(raw)
    assert cleaned == "# 深度研究报告\n\n可见结论。"
    assert not has_internal_material(cleaned)


def test_inline_citations_cover_first_claim_with_two_sources() -> None:
    statement = "这是一个需要证据支持的完整结论。"
    report = add_inline_citations("# 报告\n\n" + statement, {"ev_a": statement, "ev_b": statement})
    assert "[ev_a] [ev_b]" in report


def test_inline_citations_do_not_decorate_limitation_section() -> None:
    report = add_inline_citations(
        "# 报告\n\n这是一个需要证据支持的完整结论。\n\n## 局限\n\n当前材料有限，不能覆盖全部细节。",
        {"ev_a": "这是一个需要证据支持的完整结论。当前材料有限，不能覆盖全部细节。"},
    )
    assert "完整结论。 [ev_a]" in report
    assert "覆盖全部细节。 [ev_a]" not in report


def test_missing_citations_require_support_and_explicit_ids_are_preserved():
    sources = {"ev_1": "利润增加9%。", "ev_2": "营收增长8%。"}
    draft = "营收增长8%，利润增加9%。本季度新增办事处5家。"
    cited = add_inline_citations(draft, sources)
    assert cited == "营收增长8% [ev_2]，利润增加9%。 [ev_1]本季度新增办事处5家。"
    assert add_inline_citations(cited, sources) == cited
    assert add_inline_citations("营收增长8% [ev_1]", sources) == "营收增长8% [ev_1]"
    assert add_inline_citations(draft, ["ev_1", "ev_2"]) == draft
    assert add_inline_citations("利润下降9%。", sources) == "利润下降9%。"


def test_do_not_automatically_pick_a_side_when_sources_disagree():
    sources = {"ev_1": "营收下降8%。", "ev_2": "营收增长8%。"}
    assert add_inline_citations("营收增长8%。", sources) == "营收增长8%。"


def test_citations_stay_with_strongest_authority_tier() -> None:
    official = SimpleNamespace(result_id="ev_official", score=0.7, metadata=SimpleNamespace(domain="docs.brand.com", extra={"authority_rank": 3}))
    secondary = SimpleNamespace(result_id="ev_secondary", score=0.9, metadata=SimpleNamespace(domain="docs.other.com", extra={"authority_rank": 2}))
    assert citation_evidence_ids([secondary, official]) == ["ev_official"]


def test_verifier_rejects_null_consistency_and_uncited_claims() -> None:
    report = "# 报告\n\n这是第一条有引用的完整结论 [ev_a]\n\n这是第二条没有引用的完整结论。\n\n## 局限\n\n来源有限。"
    verifier = DeterministicVerifiers(
        run_id="run-1", source_mode=SourceMode.GRAPHRAG,
        report=report, evidence=[evidence("ev_a")],
    )
    assert verifier.citation_integrity().passed is False
    assert verifier.claim_support().passed is False
    assert verifier.report_consistency(None).passed is False


def test_verifier_uses_only_cited_sources_for_diversity() -> None:
    report = "# 报告\n\n这是一个有来源支持的完整结论 [ev_a]"
    verifier = DeterministicVerifiers(
        run_id="run-1", source_mode=SourceMode.GRAPHRAG, report=report,
        evidence=[evidence("ev_a", "doc-1"), evidence("ev_b", "doc-2")],
    )
    assert verifier.source_diversity().passed is False


@pytest.mark.parametrize("mode", ["compact", "reserved", "repair"])
async def test_offline_report_paths_cite_facts_without_citing_budget_notes(mode):
    from deepresearch_agent.harness.workflow import PlanExecuteReportDriver, _evidence_only_report

    context = RunContext(
        run_id="run_test", session_id="session_test", trigger_message_id="message_test",
        source_mode="graphrag", workflow_mode="plan_execute_report", status="reporting",
        original_query="总结本季度的经营结果",
    )
    item = RetrievalResult(
        result_id="ev_report", granularity="Chunk", source="local_search", source_mode="graphrag",
        evidence="本季度营收增长8.5%。利润同比下降3%。", score=0.9,
        metadata=RetrievalMetadata(source_id="doc", source_type="chunk", content_hash="a" * 64),
    )
    driver = PlanExecuteReportDriver(context, SimpleNamespace())
    driver.evidence_results = lambda: [(None, None, "local_search", item)]
    if mode == "repair":
        body, selected = _evidence_only_report([item])
        assert selected == [item]
    else:
        driver._uses_compact_report = lambda: mode == "compact"
        driver._requires_reserved_budget_fallback = lambda: mode == "reserved"
        body = await driver.report()
    assert "8.5%" in body and "## 局限" in body
    assert "[ev_" not in body.split("## 局限", 1)[1]
    if mode != "reserved":
        assert body.count("[ev_report]") == 2
    verdict = await ContractEvaluator().evaluate(
        run_id=context.run_id, source_mode=context.source_mode, report=body,
        evidence=[{**evidence(item.result_id, "doc"), "summary": item.evidence}],
        consistency_passed=True, evidence_card_coverage=driver.evidence_card_coverage(),
    )
    assert verdict.passed, verdict.failures
