"""Evaluate the actual compact report writer against labeled source sentences, offline."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from deepresearch_agent.agents.multi_agent.core.retrieval_result import RetrievalMetadata, RetrievalResult
from deepresearch_agent.harness.claims import CITATION, clean, extract_claims
from deepresearch_agent.harness.grounding import EvidenceIndex
from deepresearch_agent.harness.run_context import RunContext
from deepresearch_agent.harness.workflow import PlanExecuteReportDriver


def compact(query: str, sources: dict[str, str]) -> str:
    """The writer sees only the question and the ordered sources, never the labels."""
    context = RunContext(
        run_id="run_eval", session_id="session_eval", trigger_message_id="msg_eval",
        source_mode="graphrag", workflow_mode="plan_execute_report", status="reporting",
        original_query=query,
    )
    items = [
        RetrievalResult(result_id=key, granularity="Chunk", source="local_search",
                        evidence=text, metadata=RetrievalMetadata(source_id=key, source_type="chunk"))
        for key, text in sources.items()
    ]
    driver = PlanExecuteReportDriver(context, SimpleNamespace())
    driver.evidence_results = lambda: [(None, None, "local_search", item) for item in items]
    return driver._build_compact_report().final_report


def validate(case: dict) -> None:
    sources = case["sources"]
    if not sources or any(not CITATION.fullmatch(f"[{key}]") for key in sources):
        raise ValueError("Invalid source IDs")
    for label in case["expected"]:
        if label["sentence"] not in sources.get(label["id"], ""):
            raise ValueError("Expected sentence missing from labeled source")
    for text in case["forbidden"]:
        if not any(text in body for body in sources.values()):
            raise ValueError("Missing distractor sentence")
    expected = {clean(item["sentence"]) for item in case["expected"]}
    if expected.intersection(map(clean, case["forbidden"])):
        raise ValueError("Conflicting labels")


def evaluate(cases: list[dict]) -> dict:
    if not cases or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Provide nonempty cases with unique IDs")
    stats = Counter(cases=len(cases), answerable=0, expected=0, recovered=0, clean_answers=0,
                    without_answer=0, abstained=0, statements=0, supported=0, distractors=0)
    errors = []
    for case in cases:
        validate(case)
        sources = case["sources"]
        report = compact(case["query"], sources)
        claims = extract_claims(report)
        expected = {(clean(e["sentence"]), (e["id"],)) for e in case["expected"]}
        forbidden = set(map(clean, case["forbidden"]))
        # An explicit lack of evidence is allowed only on unanswerable inputs.
        abstains = (not CITATION.search(report) and len(claims) == 1
                    and any(term in claims[0].text for term in ("没有检索到", "未找到", "证据不足")))
        if abstains:
            claims = []
        emitted = {(c.text, c.citations) for c in claims}
        recovered = len(emitted & expected)
        distractors = sum(c.text in forbidden for c in claims)
        supported = EvidenceIndex(sources).verify(claims)["supported"]
        stats.update(expected=len(expected), recovered=recovered, statements=len(claims),
                     supported=supported, distractors=distractors)
        if expected:
            stats["answerable"] += 1
            ok = emitted == expected and len(claims) == supported == len(expected)
            stats["clean_answers"] += int(ok)
        else:
            stats["without_answer"] += 1
            ok = abstains
            stats["abstained"] += int(ok)
        if not ok:
            errors.append({"id": case["id"], "missing": len(expected) - recovered,
                           "extra": len(claims) - recovered, "distractors": distractors})
    return {"total": stats, "errors": errors}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=ROOT / "evals/system/report_evidence.jsonl")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(json.dumps(evaluate(rows), ensure_ascii=False, indent=2))
