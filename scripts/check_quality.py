"""Run the frozen, model-free evidence and report regression suites."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.evaluate_claim_grounding import evaluate as claims
from scripts.evaluate_answerability import evaluate as pairs
from scripts.evaluate_report_evidence import evaluate as reports
from scripts.evaluate_semantic_recall import evaluate as recall


# Hash parsed JSON so line endings and formatting do not depend on the checkout.
FINGERPRINTS = {
    "answerability": "540835fec8787a050d0778fa16e83740345ca70e64a2ac45936d36af34c83962",
    "answerability_holdout": "d75ec44b08e7876e6deb9bd20d61e793d9fe93e47bcacd726ea7d1f4a70fc9d0",
    "answerability_challenge": "7de92c5c458674ffab5a8b3bf5cc1ae7ea448601a8bfceb6a76967a069c5f97a",
    "claim_grounding": "0f1c0a4927c628afebd16d7dff1f1613a14f3cc0a5bb6966065a7d755d3ecc50",
    "semantic_recall": "1d9315d95b1e73447d39388e7f51fd4cf4fb5052a91e4086a9566277e48e76d0",
    "semantic_recall_holdout": "79df3c163d855301a96666098887068d9ada70f36f62424749f68d93f8bb20a1",
    "contextual_evidence": "ca157a97e097c84ddfa3a511245c3078ff2c620781e0bd0a9bcf389eac36b389",
    "contextual_evidence_holdout": "189fff146f3dd7c0ffbdb7648e75680da5d628f34886da5426ba0f6752d47f96",
    "report_evidence": "9c3d8234ea05283b4ebec22f30eb7976571769cf4b62cc5a81b09e6236c24e02",
    "report_evidence_holdout": "419dcd38151020a5e7e6a928b19445ccdc9d94b0af7cf0756aa3748c68cbb472",
}

MINIMUM = {
    "answerability": {"clean_answers": 16, "recovered": 16, "abstained": 16, "both_correct": 16},
    "answerability_holdout": {"clean_answers": 15, "recovered": 15, "abstained": 16, "both_correct": 15},
    "answerability_challenge": {"clean_answers": 15, "recovered": 15, "abstained": 15, "both_correct": 14},
    "claim_grounding": {"true_accepts": 8, "true_rejects": 20},
    "semantic_recall": {"retrieved_at_3": 16, "reverified_correct": 1},
    "semantic_recall_holdout": {"retrieved_at_3": 13},
    "contextual_evidence": {"retrieved_at_3": 20},
    "contextual_evidence_holdout": {"retrieved_at_3": 16},
    "report_evidence": {"clean_answers": 12, "recovered": 20, "abstained": 2},
    "report_evidence_holdout": {"clean_answers": 9, "recovered": 13, "abstained": 2},
}

MAX_DISTRACTORS = {
    "report_evidence": 2, "report_evidence_holdout": 0,
    "answerability": 0, "answerability_holdout": 0, "answerability_challenge": 2,
}


def load_cases(name: str, root: Path) -> list[dict]:
    path = root / f"{name}.jsonl"
    rows = [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines() if row.strip()]
    encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(encoded).hexdigest() != FINGERPRINTS[name]:
        raise ValueError(f"{name} cases or labels changed. Review the benchmark before updating its baseline.")
    return rows


def measure(name: str, rows: list[dict]) -> dict[str, int]:
    if name == "claim_grounding":
        result = claims(rows)
        rules = result["methods"]["rules"]
        return {"positive": result["positive"], "negative": result["negative"],
                "true_accepts": rules["true_accepts"], "true_rejects": rules["true_rejects"],
                "false_accepts": len(rules["false_accepts"])}
    if name in MAX_DISTRACTORS:
        evaluate = pairs if name.startswith("answerability") else reports
        total = dict(evaluate(rows)["total"])
        return {**total, "unsupported": total["statements"] - total["supported"]}
    return dict(recall(rows)["total"])


def regressions(name: str, totals: dict[str, int]) -> list[str]:
    if name in MAX_DISTRACTORS:
        maximum = {"distractors": MAX_DISTRACTORS[name], "unsupported": 0}
    else:
        maximum = {"false_accepts": 0}
        if name != "claim_grounding":
            maximum["wrong_citations"] = 0
    errors = []
    for key, minimum in MINIMUM[name].items():
        if totals[key] < minimum:
            errors.append(f"{name}.{key} {totals[key]} < {minimum}")
    for key, limit in maximum.items():
        if totals[key] > limit:
            errors.append(f"{name}.{key} {totals[key]} > {limit}")
    return errors


def main() -> int:
    errors = []
    for name in FINGERPRINTS:
        totals = measure(name, load_cases(name, ROOT / "evals/system"))
        print(name, json.dumps(totals, sort_keys=True))
        errors.extend(regressions(name, totals))
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print(f"Passed {len(FINGERPRINTS)} offline regression suites")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
