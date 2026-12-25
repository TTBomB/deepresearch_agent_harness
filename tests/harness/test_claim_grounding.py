"""Content checks must not pass merely because two valid IDs were attached."""
import pytest

from deepresearch_agent.harness.contracts import ContractEvaluator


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
