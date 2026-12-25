import json
from pathlib import Path

import pytest

from scripts.evaluate_semantic_recall import evaluate


def test_evaluation_separates_candidate_retrieval_and_reverified_support():
    result = evaluate([
        {"id": "a", "group": "control", "source": "列车今日停运。",
         "positive": "列车今日停运。", "negative": "图书馆今日闭馆。"},
        {"id": "b", "group": "control", "source": "商品可于门店领取。",
         "positive": "购买后可以自提。", "negative": "商品一律免运费。"},
    ])
    assert result["total"] == dict(positives=2, negatives=2, retrieved_at_3=2, accepted_correct=1,
                                   reverified_correct=1, false_accepts=0, wrong_citations=0)
    assert "context" not in result


def test_context_outcomes_exclude_distractors_and_repeat_verification(monkeypatch):
    def infer(premise, claim):
        if "。" not in premise:
            return "neutral", 0.97
        return "entailment", 0.91 if "编程" in claim else 0.74

    monkeypatch.setattr("scripts.evaluate_semantic_recall.get_inference", lambda _: infer)
    result = evaluate([
        {"id": "a", "group": "pair", "source": "北岸图书馆开放新馆。该馆每周提供编程课。",
         "positive": "北岸图书馆每周提供编程课。", "negative": "北岸图书馆每周提供历史课。"},
        {"id": "b", "group": "control", "source": "列车今日停运。",
         "positive": "列车今日停运。", "negative": "列车今日晚点。"},
    ], model_dir="stub", use_context=True)
    counts = result["context"]
    assert counts["positive"]["supported"] == counts["negative"]["below_threshold"] == 1
    for outcomes in counts.values():
        assert outcomes["no_window"] == 1 and sum(outcomes.values()) == 2
    assert result["total"]["reverified_correct"] == 2
    assert result["total"]["false_accepts"] == 0


def test_development_and_holdout_have_no_shared_sources_or_statements():
    root = Path(__file__).resolve().parents[2] / "evals/system"
    samples = []
    for name, size in [("semantic_recall", 24), ("semantic_recall_holdout", 20)]:
        rows = [json.loads(line) for line in (root / f"{name}.jsonl").read_text("utf-8").splitlines()]
        assert len(rows) == size
        samples.append({row[key] for row in rows for key in ("source", "positive", "negative")})
    assert samples[0].isdisjoint(samples[1])


def test_invalid_pool_cannot_produce_successful_metrics():
    with pytest.raises(ValueError, match="unique source IDs"):
        evaluate([{"id": "same", "source": "one"}, {"id": "same", "source": "two"}])
