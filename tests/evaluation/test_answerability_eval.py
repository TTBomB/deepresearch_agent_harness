import pytest

from scripts import check_quality as gates
from scripts import evaluate_answerability as paired
from scripts import evaluate_report_evidence as reports


ROW = {"id": "pair", "query": "阅览室什么时候闭馆？", "answer_id": "ev_a",
       "sources": {"ev_a": "阅览室周二闭馆。", "ev_b": "自习室周三闭馆。"}}


@pytest.mark.parametrize(("answer", "abstain", "correct"), [
    ("阅览室周二闭馆。 [ev_a]", "当前材料中未找到可直接回答该问题的完整证据。", 1),
    ("阅览室周二闭馆。 [ev_b]", "证据不足。", 0),
    ("证据不足。", "证据不足。", 0),
    ("阅览室周二闭馆。 [ev_a]", "", 0),
    ("阅览室周二闭馆。 [ev_a]", "自习室周三闭馆。 [ev_b]", 0),
])
def test_pair_requires_both_an_exact_citation_and_explicit_abstention(monkeypatch, answer, abstain, correct):
    seen = []

    def write(query, sources):
        seen.append((query, sources))
        return answer if "ev_a" in sources else abstain

    monkeypatch.setattr(reports, "compact", write)
    assert paired.evaluate([ROW])["total"]["both_correct"] == correct
    assert seen == [(ROW["query"], ROW["sources"]), (ROW["query"], {"ev_b": ROW["sources"]["ev_b"]})]


def test_no_duplicate_or_ambiguous_pairs():
    with pytest.raises(ValueError):
        paired.evaluate([ROW, ROW])
    with pytest.raises(ValueError):
        paired.evaluate([{**ROW, "sources": {"ev_a": "原文。", "ev_b": "原文。"}}])


def test_paired_splits_have_no_shared_questions_or_source_sentences():
    seen = set()
    for name in ("answerability", "answerability_holdout", "answerability_challenge"):
        rows = gates.load_cases(name, gates.ROOT / "evals/system")
        assert len(rows) == 16
        for row in rows:
            texts = {row["id"], row["query"], *row["sources"].values()}
            assert len(texts) == 5 and seen.isdisjoint(texts)
            seen.update(texts)
