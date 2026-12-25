import json
from pathlib import Path

import pytest

from scripts import evaluate_report_evidence as scoring


def test_correct_source_required_and_unrelated_exact_quotes_cost_precision(monkeypatch):
    case = {
        "id": "check", "query": "图书馆何时开门？",
        "sources": {"ev_a": "图书馆九点开门。餐厅十点开门。", "ev_b": "图书馆九点开门。"},
        "expected": [{"id": "ev_a", "sentence": "图书馆九点开门。"}],
        "forbidden": ["餐厅十点开门。"],
    }
    monkeypatch.setattr(scoring, "compact", lambda *_: "图书馆九点开门。 [ev_b]\n餐厅十点开门。 [ev_a]")
    stats = scoring.evaluate([case])["total"]
    assert stats["supported"] == 2
    assert stats["recovered"] == stats["clean_answers"] == 0 and stats["distractors"] == 1
    monkeypatch.setattr(scoring, "compact", lambda *_: "图书馆九点开门。 [ev_a]")
    assert scoring.evaluate([case])["total"]["clean_answers"] == 1
    monkeypatch.setattr(scoring, "compact", lambda *_: "")
    assert scoring.evaluate([{**case, "expected": []}])["total"]["abstained"] == 0
    with pytest.raises(ValueError, match="unique"):
        scoring.evaluate([case, case])


def test_report_cases_are_disjoint_and_each_label_exists():
    root = Path(__file__).resolve().parents[2] / "evals/system"
    samples = []
    for name, size in (("report_evidence", 16), ("report_evidence_holdout", 12)):
        rows = [json.loads(line) for line in (root / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
        assert len(rows) == len({case["id"] for case in rows}) == size
        for case in rows:
            scoring.validate(case)
        samples.append({text for c in rows for text in [c["id"], c["query"], *c["sources"].values()]})
    assert samples[0].isdisjoint(samples[1])
