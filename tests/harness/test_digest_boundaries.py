"""The audit trail covers every input. A prompt can show only whole, labeled excerpts."""
from unittest.mock import Mock

import pytest

from deepresearch_agent.agents.multi_agent.reporter.base_reporter import BaseReporter
from deepresearch_agent.agents.multi_agent.reporter.evidence_cards import EvidenceCard, EvidenceCardPipeline
from deepresearch_agent.agents.multi_agent.reporter.outline_builder import ReportOutline, SectionOutline
from deepresearch_agent.agents.multi_agent.reporter.section_writer import SectionWriter
from deepresearch_agent.context.tokens import count_tokens
from deepresearch_agent.harness.claims import CITATION


def make_card(i, sentence):
    return EvidenceCard(evidence_id=f"ev_{i}", source_id=f"src-{i}", summary=sentence,
                        content_hash=str(i), original_evidence_ref=str(i), claims=[sentence],
                        token_count=count_tokens(sentence))


@pytest.mark.parametrize("batch_size", [1, 4, 15])
def test_nonshrinking_batches_collapse_and_never_claim_hidden_sources(monkeypatch, batch_size):
    pipeline = EvidenceCardPipeline(section_token_budget=1000, digest_max_tokens=600,
                                    max_cards_per_section_call=batch_size)
    cards = [make_card(i, "记录" * 174 + f"第{i}项。") for i in range(24)]
    # Guard against a regression hanging the test suite itself.
    merge = pipeline._digest_digest_level
    iterations = []

    def bounded(level):
        iterations.append(len(level))
        assert len(iterations) <= len(cards)
        return merge(level)

    monkeypatch.setattr(pipeline, "_digest_digest_level", bounded)
    entries, digests = pipeline.section_inputs(cards)
    assert iterations and 0 < len(entries) <= batch_size
    assert count_tokens("\n".join(entry.evidence for entry in entries)) <= 1000
    assert [key for d in digests for key in d.evidence_ids] == [card.evidence_id for card in cards]
    visible = [key for entry in entries for key in entry.metadata.extra["digest_evidence_ids"]]
    assert visible == [key for d in digests for key in CITATION.findall(d.summary)]
    assert 0 < len(visible) < len(cards)
    assert all(d.token_count <= 600 and d.summary.endswith("。") for d in digests)


def test_budget_skips_oversized_facts_without_cutting_off_a_restriction():
    pipeline = EvidenceCardPipeline(digest_max_tokens=100)
    note = "公园全年免费。儿童除外。"
    cards = [make_card(1, "正文" * 190 + "。"), make_card(2, note)]
    digest = pipeline._cards_digest(cards, index=0, level=1)
    assert digest.visible_evidence_ids == ["ev_2"]
    assert digest.summary == "[ev_2] 公园全年免费。 儿童除外。"
    assert pipeline._truncate_tokens(cards[0].summary + note, 60) == "公园全年免费。 儿童除外。"


def test_section_reuse_preserves_visible_and_processed_ids_separately():
    cards = [make_card(i, "材料" * 14 + f"第{i}条。") for i in range(12)]
    pipeline = EvidenceCardPipeline(section_token_budget=1000, digest_max_tokens=100, max_cards_per_section_call=1)
    reporter = object.__new__(BaseReporter)
    reporter._evidence_card_pipeline = pipeline
    llm = Mock()
    llm.invoke.return_value.content = "报告正文。"
    reporter._section_writer = SectionWriter(llm=llm)
    reporter._save_stage_checkpoint = Mock()
    ids = [card.evidence_id for card in cards]
    section = SectionOutline(section_id="one", title="评估", summary="关键结果", evidence_ids=ids)
    outline = ReportOutline(report_type="long_document", title="报告", sections=[section])
    args = dict(report_id="draft", outline=outline, cards=cards, evidence_fingerprint=dict.fromkeys(ids, "v1"))
    [first], processed, digests = reporter._generate_sections_from_cards(**args, section_cache_index={})
    assert first.processed_evidence_ids == processed == ids
    assert first.used_evidence_ids == digests["one"][0]["visible_evidence_ids"]
    assert 0 < len(first.used_evidence_ids) < len(ids)
    cached = reporter._save_stage_checkpoint.call_args.args[-1]
    [second], _, _ = reporter._generate_sections_from_cards(**args, section_cache_index={"one": cached})
    assert second == first and llm.invoke.call_count == 1
    args["evidence_fingerprint"][ids[-1]] = "v2"
    reporter._generate_sections_from_cards(**args, section_cache_index={"one": cached})
    assert llm.invoke.call_count == 2
