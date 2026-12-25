"""Offline, paired comparison on the same hand-labelled evidence and claim texts."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from deepresearch_agent.harness.claims import extract_claims
from deepresearch_agent.harness.grounding import EvidenceIndex
from deepresearch_agent.harness.local_nli import get_inference
from deepresearch_agent.harness.local_retrieval import get_encoder


def evaluate(cases: list[dict], model_dir: str | None = None, retrieval_dir: str | None = None) -> dict:
    infer = get_inference(model_dir)
    encoder = get_encoder(retrieval_dir)
    positives = {item["id"] for item in cases if item["expected"] == "supported"}
    accepted = {"id_only": set(), "rules": set()}
    if infer:
        accepted.update(raw_nli=set(), hybrid=set())
    if encoder:
        accepted["semantic_retrieval"] = set()
    seen = set()
    for case in cases:
        key = case["id"]
        if key in seen or case["expected"] not in {"supported", "contradicted", "insufficient"}:
            raise ValueError(f"Invalid case or duplicate ID: {key}")
        seen.add(key)
        evidence = {"ev_test": case["evidence"]}
        claims = extract_claims(case["claim"] + " [ev_test]")
        if len(claims) != 1 or claims[0].citations != ("ev_test",):
            raise ValueError(f"Expected one claim and one valid ID: {key}")
        accepted["id_only"].add(key)
        if EvidenceIndex(evidence).verify(claims)["supported"]:
            accepted["rules"].add(key)
        if infer:
            label, score = infer(case["evidence"], case["claim"])
            if label == "entailment" and score >= 0.65:
                accepted["raw_nli"].add(key)
            if EvidenceIndex(evidence, infer).verify(claims)["supported"]:
                accepted["hybrid"].add(key)
        if encoder and EvidenceIndex(evidence, infer, encoder=encoder).verify(claims)["supported"]:
            accepted["semantic_retrieval"].add(key)

    return {
        "cases": len(seen), "positive": len(positives), "negative": len(seen - positives),
        "methods": {
            name: {
                "true_accepts": len(ids & positives), "false_accepts": sorted(ids - positives),
                "false_rejects": sorted(positives - ids), "true_rejects": len(seen - positives - ids),
            } for name, ids in accepted.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=ROOT / "evals/system/claim_grounding.jsonl")
    parser.add_argument("--model-dir", help="Optional verified local model directory")
    parser.add_argument("--retrieval-dir", help="Optional verified multilingual E5 directory")
    args = parser.parse_args()
    cases = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(json.dumps(evaluate(cases, args.model_dir, args.retrieval_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
