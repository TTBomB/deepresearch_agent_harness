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
