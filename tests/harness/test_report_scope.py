"""Question scope must survive ranking, repair and the production report paths."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from deepresearch_agent.agents.multi_agent.core.retrieval_result import RetrievalMetadata, RetrievalResult
from deepresearch_agent.config import settings
from deepresearch_agent.harness.contracts import ContractEvaluator
from deepresearch_agent.harness.evidence import EvidenceLedger
from deepresearch_agent.harness.recovery import classify_verification_failures
from deepresearch_agent.harness.report_evidence import select_excerpts
from deepresearch_agent.harness.report_safety import NO_MATCH
from deepresearch_agent.harness.report_scope import fact_scope
from deepresearch_agent.harness.run_context import RunContext
from deepresearch_agent.harness.workflow import PlanExecuteReportDriver, _evidence_only_report
from deepresearch_agent.search.tool.deep_research_tool import DeepResearchTool


QUESTION = "长岭书院北区的阅览室周几闭馆？"
WRONG = "长岭书院南区的阅览室每周一闭馆。长岭书院北区的美术馆每周三闭馆。"
RIGHT = "长岭书院北区的阅览室每星期五闭馆。"


def source(text):
    return RetrievalResult(
        result_id="ev_archive", granularity="Chunk", source="local_search", evidence=text,
        metadata=RetrievalMetadata(source_id="archive", source_type="chunk"),
    )


def make_driver(query, **options):
    context = RunContext(
        run_id="run_scope", session_id="session", trigger_message_id="message", original_query=query,
        source_mode="graphrag", workflow_mode="plan_execute_report", status="reporting",
        config_snapshot={"report_type": "brief", **options},
    )
    driver = PlanExecuteReportDriver(context, SimpleNamespace())
    task = SimpleNamespace(description="阅览室开放安排")
    driver.planner_result = SimpleNamespace(plan_spec=SimpleNamespace(task_graph=SimpleNamespace(nodes=[task])))
    return driver


@pytest.mark.parametrize(("question", "right", "wrong"), [
    (QUESTION, RIGHT, WRONG),
    ("丹谷展厅周四几点开门？", "丹谷展厅周四九点开门。", "丹谷展厅周四照常开门。"),
    ("赤松步道的限宽是多少米？", "赤松步道的限宽为２.５米。", "赤松步道的限宽为250厘米。"),
    ("晚班车从南站开往江口站需要多少分钟？", "晚班车从南站开往江口站需要28分钟。",
     "晚班车从江口站开往南站需要31分钟。"),
    ("河口中学的队员人数是多少？", "河口中学的队员人数为三十人。", "河口中学的队员人数将在2027年公布。"),
    ("How many parcels arrived at Moss Dock?", "In batch 4, 16 parcels arrived at Moss Dock.",
     "In batch 4, parcels arrived at Moss Dock."),
    ("星山隧道的设计寿命是多少年？", "星山隧道的设计寿命为80年。", "星山隧道的设计寿命由2名专家核定。"),
    ("天和馆的座位数是多少？", "天和馆的座位数为48个。", "天和馆的座位数未公布。"),
    ("花语展馆A区周几休息？", "花语展馆A区周3休息。", "花语展馆B区周三休息。"),
    ("金石港今年出口的设备总量是多少？", "今年金石港出口的设备总量为138台。", "去年金石港出口的设备总量为220台。"),
    ("青岚桥的竣工日期是哪天？", "青岚桥在九月三日竣工。", "青岚桥的竣工日期待定。"),
    ("绿野影院的售票处在哪里？", "绿野影院的售票处设在北门。", "绿野影院的售票处正在装修。"),
    ("How long is the trip from Glen to Tulip?", "The trip from Glen to Tulip is 24 minutes.",
     "The trip from Tulip to Glen is 19 minutes."),
    ("Where can guests pick up East Hall badges?", "Guests can pick up East Hall badges at reception.",
     "Guests can pick up East Hall badges at a location to be announced."),
    ("How many tickets did Moss Hall sell in 2025?", "Moss Hall did sell 34 tickets in 2025.",
     "Moss Hall did sell tickets in 2025."),
])
def test_scope_requires_specifics_and_a_value_in_the_same_sentence(question, right, wrong):
    scope = fact_scope(question)
    assert scope and scope.matches(right)
    assert all(not scope.matches(part) for part in wrong.rstrip("。").split("。"))
    assert not select_excerpts(question, [source(wrong)], broad=True)
    assert select_excerpts(question, [source(right)])


@pytest.mark.parametrize("query", [
    "展会在哪里举办，几点开门？", "场馆向谁开放，最长多久？", "旧店什么时候关闭，新店还开吗？",
    "比较两家企业今年的收入分别是多少。", "How many seats and how much space?",
    "请总结会展中心的主要变化。", "说明各地提高供水能力的原因。", "",
])
def test_do_not_require_a_single_sentence_for_compound_or_unstructured_questions(query):
    assert fact_scope(query) is None


@pytest.mark.parametrize("options", [{"report_type": "long_document"}, {"required_sections": ["方法"]}])
def test_direct_question_routing_respects_explicit_report_format(options):
    assert not make_driver(QUESTION, **options)._uses_compact_report()
    assert not make_driver("What is the total cost?", **options)._uses_compact_report()
    driver = make_driver(QUESTION)
    driver.planner_result.plan_spec.task_graph.nodes.append(SimpleNamespace(description="另一个任务"))
    assert not driver._uses_compact_report()


@pytest.mark.asyncio
@pytest.mark.parametrize("present", [False, True])
async def test_brief_driver_verifies_answer_or_requests_new_evidence(present):
    driver = make_driver("那开放安排呢？")
    driver.context.resolved_query = QUESTION
    assert driver._uses_compact_report()
    item = source(WRONG + (RIGHT if present else NO_MATCH))
    [(item, entry)] = EvidenceLedger().assign(
        run_id=driver.context.run_id, task_id="t", tool_call_id="c", provider="graphrag", results=[item],
    )
    driver.evidence_results = lambda: [("t", "c", "local_search", item)]
    report = await driver.report()
    assert driver.report_result.report_metrics["no_matching_excerpt"] == (not present)
    verdict = await ContractEvaluator().evaluate(
        report=report, evidence=[entry], source_mode="graphrag", run_id=driver.context.run_id,
        consistency_passed=driver.report_consistency(),
    )
    assert "南区" not in report and "美术馆" not in report
    if present:
        assert verdict.passed and item.result_id in report and "星期五" in report
    else:
        assert "未找到" in report and "[ev_" not in report
        assert not verdict.passed and classify_verification_failures(verdict.failures).action == "replan"


def test_budget_fallback_repair_and_evidence_first_writing_cannot_resurrect_near_misses(monkeypatch):
    item = source(WRONG)
    driver = make_driver(QUESTION)
    driver.evidence_results = lambda: [("t", "c", "local_search", item)]
    reserved = driver._build_reserved_budget_report()
    assert "未找到" in reserved.final_report and "[ev_" not in reserved.final_report
    assert reserved.evidence_card_coverage["processed_count"] == 1
    assert reserved.report_metrics["no_matching_excerpt"]
    assert not reserved.sections[0].used_evidence_ids
    repaired, selected = _evidence_only_report([item], query=QUESTION)
    assert selected == [] and "[ev_" not in repaired

    monkeypatch.setattr(settings, "REPORT_EVIDENCE_FIRST", True)
    tool = object.__new__(DeepResearchTool)
    tool.run_id, tool._use_ledger_citations = "run_scope", True
    tool.provider_results, tool.report_query = [item], QUESTION
    llm = Mock()
    assert "证据不足" in tool._write_source_answer("内部任务", llm)
    llm.invoke.assert_not_called()
