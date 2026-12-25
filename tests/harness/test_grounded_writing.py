"""Offline contract checks for both final research prompts and section evidence."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from deepresearch_agent.agents.multi_agent.reporter.evidence_cards import EvidenceCard, EvidenceCardPipeline
from deepresearch_agent.agents.multi_agent.reporter.outline_builder import ReportOutline, SectionOutline
from deepresearch_agent.agents.multi_agent.reporter.section_writer import SectionWriter
from deepresearch_agent.config.prompts import FINAL_ANSWER_PROMPT, SECTION_WRITE_SYSTEM_PROMPT
from deepresearch_agent.config.prompts.reasoning_prompts import GROUNDED_WRITING_RULES
from deepresearch_agent.search.tool.deeper_research.branching import write_final_answer


@pytest.mark.parametrize("ledger", [True, False])
def test_research_final_writing_defers_run_citations_and_preserves_legacy(ledger):
    answer = "甲厂在上季度生产了18吨纸。"
    tracker = Mock()
    tracker.generate_citations.return_value = {"cited_answer": answer + "[1]"}
    tool = SimpleNamespace(
        llm=Mock(), evidence_tracker=tracker, _log=Mock(), _use_ledger_citations=ledger,
    )
    tool.llm.invoke.return_value = SimpleNamespace(content=answer)
    report = write_final_answer(tool, "材料正文", "中间分析", "test")
    assert report == "<think>中间分析</think>\n\n" + answer + ("" if ledger else "[1]")
    assert tracker.generate_citations.call_count == (0 if ledger else 1)
    standard = FINAL_ANSWER_PROMPT.format(query="问题", retrieved_content="材料正文", thinking_process="分析")
    for prompt in (standard, tool.llm.invoke.call_args.args[0], SECTION_WRITE_SYSTEM_PROMPT):
        assert GROUNDED_WRITING_RULES in prompt
        assert "[result_" not in prompt


def card(key, text):
    return EvidenceCard(
        evidence_id=key, source_id=key, summary=text, claims=[text], token_count=80,
        content_hash=key, original_evidence_ref=key,
    )


def test_section_prompt_keeps_source_and_qualifier_past_legacy_slice():
    text = "研究背景。" * 48 + "本期耗电量下降了8.5%，仅涵盖东区。"
    item = EvidenceCardPipeline._card_result(card("ev_primary", text + " [ev_foreign]"))
    prompt = SectionWriter(llm=Mock())._format_evidence([item])
    assert prompt.startswith("[ev_primary] ")
    assert "8.5%，仅涵盖东区。" in prompt
    assert "ev_foreign" not in prompt


def test_digest_does_not_attribute_all_rows_to_its_first_source():
    pipeline = EvidenceCardPipeline(digest_max_tokens=600)
    rows = [card("ev_a", "甲厂本期用水量下降5%。"), card("ev_b", "乙厂本期用水量上升9%。")]
    digest = pipeline._cards_digest(rows, index=0, level=1)
    item = pipeline._digest_result(digest, rows)
    section = SectionOutline(section_id="changes", title="变化", summary="两厂用水", evidence_ids=[item.result_id])
    llm = Mock()
    llm.invoke.return_value = SimpleNamespace(content="乙厂本期用水量上升9%。 [ev_b]")
    draft = SectionWriter(llm=llm).write_section(
        outline=ReportOutline(report_type="long_document", title="工厂报告", sections=[section]),
        section=section, evidence_map={item.result_id: item},
    )
    system, message = llm.invoke.call_args.args[0]
    assert system.content == SECTION_WRITE_SYSTEM_PROMPT
    assert "[ev_a] 甲厂本期用水量下降5%。\n[ev_b] 乙厂本期用水量上升9%。" in message.content
    assert message.content.count("ev_a") == 1 and digest.digest_id not in message.content
    assert draft.used_evidence_ids == ["ev_a", "ev_b"]
    assert draft.content.endswith("[ev_b]")
