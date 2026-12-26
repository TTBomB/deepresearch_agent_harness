"""Content checks must not pass merely because two valid IDs were attached."""
import pytest

from deepresearch_agent.harness.claims import extract_claims
from deepresearch_agent.harness.contracts import ContractEvaluator
from deepresearch_agent.harness.grounding import EvidenceIndex


@pytest.mark.parametrize("text", [
    "In phase 3 of the Delta study, 18 samples passed.",
    "During round 4, 32 runners finished.",
    "在第2批测试中，27件样品合格。",
])
def test_ordinal_context_is_kept_with_its_measurement(text):
    [claim] = extract_claims(text + " [ev_ok]")
    assert claim.citations == ("ev_ok",)
    assert claim.text == text.rstrip(".。")
    assert EvidenceIndex({"ev_ok": text}).verify([claim])["supported"] == 1


@pytest.mark.parametrize("text", [
    "In phase 3 of the Delta study, 18 samples passed [ev_ok], 5 samples failed [ev_bad].",
    "第2批有12件合格 [ev_ok]，第3批有17件合格 [ev_bad]。",
])
def test_an_ordinal_does_not_merge_two_real_measurements(text):
    claims = extract_claims(text)
    assert [c.citations for c in claims] == [("ev_ok",), ("ev_bad",)]


def source(key, text):
    return {
        "run_id": "run_test", "evidence_id": f"ev_{key}", "source_mode": "web",
        "source_id": f"https://{key}.example.org", "summary": text,
    }


async def evaluate(body, first, second="公司共有一千名员工。"):
    return await ContractEvaluator().evaluate(
        run_id="run_test", source_mode="web", report=f"# 研究报告\n\n{body}",
        evidence=[source("a", first), source("b", second)], consistency_passed=True,
    )


@pytest.mark.parametrize(("claim", "premise", "supported"), [
    ("公司营业收入同比增长90%。", "公司营业收入同比下降8%。", False),
    ("公司营业收入同比增长8%。", "公司营业收入同比下降8%。", False),
    ("公司营业收入同比增长18%。", "公司营业收入同比增长8%。", False),
    ("新款电池可以连续运行五小时。", "园艺中心本周举办花卉展览。", False),
    ("该系统支持离线导出报告。", "该系统不支持离线导出报告。", False),
    ("公司营业收入同比增长8%。", "公司营业收入同比增长8%。", True),
    ("Company revenue rose by 8%.", "Company revenue fell by 8%.", False),
])
async def test_valid_ids_are_not_proof_of_support(claim, premise, supported):
    verdict = await evaluate(f"{claim} [ev_a] [ev_b]", premise)
    checks = {check.kind: check.passed for check in verdict.checks}
    assert checks["citation_integrity"] and checks["source_diversity"]
    assert checks["claim_support"] is supported
    assert verdict.passed is supported


async def test_a_second_claim_cannot_borrow_support_from_the_first():
    verdict = await evaluate(
        "公司营业收入同比增长8% [ev_a]。公司净利润同比下降30% [ev_b]。",
        "公司营业收入同比增长8%。", "公司净利润同比增长30%。",
    )
    assert "claim_support" in verdict.failures


def test_boundaries_preserve_values_dates_footnotes_and_table_cells():
    claims = extract_claims(
        "# 摘要\n1. 2025年，营收增长8.5% [^ev_12]，利润减少1,000万元。 [ev_23]\n"
        "| 项目 | 数量 |\n|---|---|\n| 员工 | 18人 [ev_34] |\n"
        "~~~\n不应核验 [ev_code]\n~~~\n## 局限\n材料仅涵盖两年。\n"
    )
    assert [(c.text, c.citations, c.line) for c in claims] == [
        ("2025年，营收增长8.5%", ("ev_12",), 2),
        ("利润减少1,000万元", ("ev_23",), 2),
        ("员工 18人", ("ev_34",), 5),
    ]
    assert len(extract_claims("营收增长8%，达到预期。 [ev_23]")) == 1


def test_do_not_treat_one_supporting_source_as_settling_a_conflict():
    result = EvidenceIndex({"ev_a": "营收增长8%。", "ev_b": "营收下滑8%。"}).verify(
        extract_claims("营收增长8%。 [ev_a] [ev_b]")
    )
    assert result["contradicted"] == 1 and result["supported"] == 0
    assert result["failures"][0]["evidence_id"] == "ev_b"


def test_conflicting_passages_from_the_same_source_do_not_cancel_out():
    result = EvidenceIndex({"ev_a": "营收增长8%。营收下降8%。"}).verify(
        extract_claims("营收增长8%。 [ev_a]")
    )
    assert result["contradicted"] == 1


def test_separate_two_trends_but_keep_a_numeric_range_together():
    claims = extract_claims("Revenue rose 8% [ev_a] and profit fell 3% [ev_b].")
    assert [item.citations for item in claims] == [("ev_a",), ("ev_b",)]
    assert len(extract_claims("Revenue grew between 8% and 10% [ev_a].")) == 1


@pytest.mark.parametrize(("claim", "text"), [
    ("华南地区本季度销量增长8%", "华北地区本季度销量增长8%"),
    ("Product B shipped 120 units", "Product A shipped 120 units"),
    ("本次调查覆盖了所有用户", "本次调查覆盖了120名用户"),
    ("该公司2025年净利润为30亿元", "该公司2024年净利润为30亿元"),
])
def test_lexical_overlap_cannot_substitute_scope_entity_or_period(claim, text):
    result = EvidenceIndex({"ev_a": text}).verify(extract_claims(claim + " [ev_a]"))
    assert result["insufficient"] == 1


@pytest.mark.parametrize(("claim", "source_text", "reason"), [
    ("营收增长18%", "营收增长8%。另有18%的员工出差。", "value_mismatch"),
    ("销量增长8个百分点", "销量增长8%", "missing_value_or_unit"),
    ("The service supports offline export", "The service does not support offline export", "negation_mismatch"),
    ("增长8%", "下降8%", "opposite_direction"),
])
def test_hard_conflicts_override_an_overconfident_model(claim, source_text, reason):
    index = EvidenceIndex({"ev_a": source_text}, lambda *_: ("entailment", 1.0))
    result = index.verify(extract_claims(claim + " [ev_a]"))
    assert result["supported"] == 0
    assert result["failures"][0]["reason"] == reason


async def test_do_not_borrow_text_from_another_run():
    other = {**source("b", "该功能已于上周上线。"), "run_id": "other"}
    verdict = await ContractEvaluator().evaluate(
        run_id="run_test", source_mode="web", report="# 本周总结\n该功能已于上周上线。 [ev_b]",
        evidence=[other], consistency_passed=True,
    )
    assert {"citation_integrity", "claim_support"} <= set(verdict.failures)
