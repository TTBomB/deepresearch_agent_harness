"""Remove only the answering source, then check both answering and abstaining."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.evaluate_report_evidence import evaluate as score_reports


def evaluate(rows: list[dict]) -> dict:
    if not rows or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Expected nonempty pairs with unique IDs")
    cases = []
    for row in rows:
        sources = row["sources"]
        answer = row["answer_id"]
        if answer not in sources or len(sources) < 2 or len(set(sources.values())) != len(sources):
            raise ValueError(f"Invalid paired sources for {row['id']}")
        others = {key: text for key, text in sources.items() if key != answer}
        for present in (True, False):
            cases.append({
                "id": row["id"] + ("/present" if present else "/missing"),
                "query": row["query"], "sources": sources if present else others,
                "expected": [{"id": answer, "sentence": sources[answer]}] if present else [],
                "forbidden": list(others.values()),
            })
    result = score_reports(cases)
    failed = {error["id"].rsplit("/", 1)[0] for error in result["errors"]}
    result["total"].update({"pairs": len(rows), "both_correct": len(rows) - len(failed)})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=ROOT / "evals/system/answerability.jsonl")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(json.dumps(evaluate(rows), ensure_ascii=False, indent=2))
