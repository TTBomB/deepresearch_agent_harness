"""Measure evidence retrieval and accepted citations separately, offline."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from deepresearch_agent.harness.claims import extract_claims
from deepresearch_agent.harness.grounding import EvidenceIndex, suggested_ids
from deepresearch_agent.harness.local_nli import get_inference
from deepresearch_agent.harness.local_retrieval import get_encoder


def evaluate(cases: list[dict], model_dir: str | None = None, retrieval_dir: str | None = None,
             *, use_context: bool = False) -> dict:
    # All queries compete against the same pool. No source ID is given to the matcher.
    sources = {"ev_" + case["id"]: case["source"] for case in cases}
    if not cases or len(cases) != len(sources):
        raise ValueError("Expected nonempty cases with unique source IDs")
    if use_context and not model_dir:
        raise ValueError("Pass --model-dir to run context verification")
    index = EvidenceIndex(sources, get_inference(model_dir), encoder=get_encoder(retrieval_dir),
                          use_context=use_context)
    stats = Counter(positives=0, negatives=0, retrieved_at_3=0, accepted_correct=0,
                    reverified_correct=0, wrong_citations=0, false_accepts=0)
    groups = {}
    errors = []
    context = {kind: Counter(no_window=0, skipped=0, supported=0, below_threshold=0,
                             neutral=0, contradiction=0) for kind in ("positive", "negative")}
    for case in cases:
        expected = "ev_" + case["id"]
        group = groups.setdefault(case["group"], Counter(positives=0, retrieved_at_3=0, accepted_correct=0))
        for kind in ("positive", "negative"):
            claims = extract_claims(case[kind])
            if len(claims) != 1 or claims[0].citations:
                raise ValueError(f"Expected one uncited claim for {case['id']}/{kind}")
            ranked = index.candidate_ids(claims[0]) if kind == "positive" else []
            matches = index.match(claims[0], suggest=True)
            if use_context:
                # Count the paired source once during suggestion only. A second
                # pass on accepted citations would bias this toward successes.
                outcome = next((m.context_outcome for m in matches if m.evidence_id == expected), None)
                context[kind][outcome or ("skipped" if expected in index.windows else "no_window")] += 1
            accepted = suggested_ids(matches)
            if kind == "positive":
                for counter in (stats, group):
                    counter["positives"] += 1
                    counter["retrieved_at_3"] += int(expected in ranked[:3])
                    counter["accepted_correct"] += int(accepted == [expected])
                if accepted == [expected]:
                    cited = replace(claims[0], citations=tuple(accepted))
                    stats["reverified_correct"] += index.verify([cited])["supported"]
                if any(key != expected for key in accepted):
                    stats["wrong_citations"] += 1
                    errors.append(case["id"] + "/wrong_source")
            else:
                stats["negatives"] += 1
                if accepted:
                    stats["false_accepts"] += 1
                    errors.append(case["id"] + "/false_accept")
    result = {"total": stats, "groups": groups, "errors": errors}
    if use_context:
        result["context"] = context
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=ROOT / "evals/system/semantic_recall.jsonl")
    parser.add_argument("--model-dir", help="Verified local NLI directory")
    parser.add_argument("--retrieval-dir", help="Verified local multilingual E5 directory")
    parser.add_argument("--context", action="store_true", help="Verify eligible adjacent evidence pairs")
    args = parser.parse_args()
    cases = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(json.dumps(evaluate(cases, args.model_dir, args.retrieval_dir, use_context=args.context),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
