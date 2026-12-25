"""In-memory rankings exercise the verifier without a model or network."""
import numpy as np
import pytest

from deepresearch_agent.harness.claims import extract_claims
from deepresearch_agent.harness.grounding import EvidenceIndex, suggested_ids


def encode(texts):
    return np.array([[1.0, 0.0] if text.startswith("query: ") or "harbour" in text
                     else [0.0, 1.0] for text in texts])


def infer(premise, claim):
    return ("entailment", 0.9) if "harbour" in premise else ("neutral", 0.98)


def test_rerank_only_abstentions_and_bound_candidate_count():
    docs = {f"ev_{i}": f"港口上月举行展览 {i}。" for i in range(6)}
    docs["ev_final"] = "The harbour closes at dusk."
    [claim] = extract_claims("港口在黄昏关闭。")
    previous = EvidenceIndex(docs, infer)
    assert not suggested_ids(previous.match(claim, suggest=True))
    calls = []

    def count(premise, hypothesis):
        calls.append(premise)
        return infer(premise, hypothesis)

    index = EvidenceIndex(docs, count, encoder=encode)
    assert index.candidate_ids(claim)[0] == "ev_final"
    assert not calls  # Retrieval metrics must not inspect verifier decisions.
    assert suggested_ids(index.match(claim, suggest=True)) == ["ev_final"]
    assert len(calls) == len(set(calls)) <= 6


def test_explicit_citations_only_encode_their_own_passages():
    calls = []

    def observe(texts):
        calls.extend(texts)
        return encode(texts)

    docs = {"ev_a": "港口附近有咖啡店。The harbour closes at dusk.", "ev_b": "Weather forecast."}
    index = EvidenceIndex(docs, infer, encoder=observe)
    assert index.verify(extract_claims("港口在黄昏关闭。 [ev_b]"))["supported"] == 0
    assert not any("harbour" in text for text in calls)
    assert index.verify(extract_claims("港口在黄昏关闭。 [ev_a]"))["supported"] == 1
    assert index.verify(extract_claims("港口在黄昏关闭。 [ev_b]"))["supported"] == 0
    assert index.verify(extract_claims("港口在黄昏关闭。"))["supported"] == 0


def test_retrieval_cannot_override_support_or_conflict():
    def unexpected(_):
        raise AssertionError("No additional retrieval for decisive citations")

    docs = {"ev_a": "营收增长8%。The harbour closes at dusk."}
    index = EvidenceIndex(docs, infer, encoder=unexpected)
    assert index.verify(extract_claims("营收增长8%。 [ev_a]"))["supported"] == 1
    assert index.verify(extract_claims("营收下降8%。 [ev_a]"))["contradicted"] == 1
    assert index.verify(extract_claims("营收增长80%。 [ev_a]"))["contradicted"] == 1


@pytest.mark.parametrize("model", [None, lambda *_: ("neutral", 1.0)])
def test_similarity_alone_cannot_approve_or_borrow_a_number(model):
    docs = {"ev_a": "港口昨日开会。The harbour closes at dusk."}
    index = EvidenceIndex(docs, model, encoder=encode)
    for text in ["港口在黄昏关闭。", "港口在18时关闭。"]:
        [claim] = extract_claims(text)
        assert not suggested_ids(index.match(claim, suggest=True))


def test_similar_vectors_do_not_bypass_unit_checks():
    docs = {"ev_a": "港口昨日开会。The harbour is 30 km away."}
    index = EvidenceIndex(docs, infer, encoder=encode)
    result = index.verify(extract_claims("港口距离30米。 [ev_a]"))
    assert result["insufficient"] == 1
    assert result["failures"][0]["reason"] == "missing_value_or_unit"


def test_mixed_scripts_get_a_slot_without_widening_top_three():
    def mostly_chinese(texts):
        return np.array([[0.8, 0.6] if "harbour" in text else [1.0, 0.0] for text in texts])

    docs = {f"ev_{i}": "港口的旧照片。" for i in range(4)}
    docs["ev_en"] = "The harbour closes at dusk."
    index = EvidenceIndex(docs, infer, encoder=mostly_chinese)
    [claim] = extract_claims("港口在黄昏关闭。")
    assert index.candidate_ids(claim) == ["ev_0", "ev_1", "ev_en"]
    assert suggested_ids(index.match(claim, suggest=True)) == ["ev_en"]


def test_second_cited_source_can_still_contradict_a_supported_first_source():
    docs = {"ev_a": "港口在黄昏关闭。", "ev_b": "港口有船只。The harbour stays open all night."}

    def conflicting(premise, _):
        return ("contradiction", 0.95) if "harbour" in premise else ("neutral", 0.95)

    stats = EvidenceIndex(docs, conflicting, encoder=encode).verify(
        extract_claims("港口在黄昏关闭。 [ev_a] [ev_b]")
    )
    assert stats["contradicted"] == 1
    assert stats["failures"][0]["evidence_id"] == "ev_b"


async def test_suggestion_and_contract_evaluation_share_the_same_retrieval_mode(monkeypatch):
    from deepresearch_agent.harness import local_nli, local_retrieval
    from deepresearch_agent.harness.contracts import ContractEvaluator
    from deepresearch_agent.harness.report_safety import add_inline_citations

    monkeypatch.setattr(local_retrieval, "get_encoder", lambda _: encode)
    monkeypatch.setattr(local_nli, "get_inference", lambda _: infer)
    docs = {"ev_a": "港口昨日开会。The harbour closes at dusk."}
    draft = "# 开放时间\n港口在黄昏关闭。\n## 局限\n仅一个来源。"
    report = add_inline_citations(draft, docs)
    assert report.count("[ev_a]") == 1
    verdict = await ContractEvaluator().evaluate(
        run_id="semantic", source_mode="web", report=report, consistency_passed=True,
        evidence=[{"run_id": "semantic", "source_id": "notice", "source_mode": "web",
                   "summary": docs["ev_a"], "evidence_id": "ev_a"}],
    )
    assert verdict.passed
    check = next(c for c in verdict.checks if c.kind == "claim_support")
    assert check.observed["actual"]["retrieval"] == "multilingual_e5"
