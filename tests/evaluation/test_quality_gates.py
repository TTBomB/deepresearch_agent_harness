"""Regression checks fail on data drift, lost answers and unsupported content."""
import pytest

from scripts import check_quality as gates


def test_changed_labels_do_not_silently_replace_the_baseline(tmp_path):
    name = "claim_grounding"
    (tmp_path / f"{name}.jsonl").write_text('{"id": "single"}', encoding="utf-8")
    with pytest.raises(ValueError, match="labels changed"):
        gates.load_cases(name, tmp_path)


@pytest.mark.parametrize(("name", "metric", "bad"), [
    ("claim_grounding", "false_accepts", 1),
    ("semantic_recall_holdout", "wrong_citations", 1),
    ("contextual_evidence", "retrieved_at_3", 19),
    ("report_evidence", "unsupported", 1),
    ("report_evidence", "abstained", 1),
    ("report_evidence_holdout", "clean_answers", 8),
    ("report_evidence_holdout", "recovered", 12),
    ("report_evidence_holdout", "distractors", 1),
    ("report_evidence_holdout", "abstained", 1),
    ("answerability", "recovered", 15),
    ("answerability_holdout", "abstained", 15),
    ("answerability_challenge", "clean_answers", 14),
    ("answerability_challenge", "both_correct", 13),
    ("answerability_challenge", "distractors", 3),
])
def test_each_regression_fails_the_command(monkeypatch, name, metric, bad):
    def measure(key, _):
        return {**gates.MINIMUM[key], "false_accepts": 0, "wrong_citations": 0,
                "unsupported": 0, "distractors": 0, **({metric: bad} if name == key else {})}

    monkeypatch.setattr(gates, "measure", measure)
    assert gates.main() == 1
