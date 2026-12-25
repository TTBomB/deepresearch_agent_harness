"""Read completed DeepResearch checkpoints locally and print aggregate counters only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sqlite3
import sys
from contextlib import closing
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from deepresearch_agent.agents.multi_agent.core.retrieval_result import RetrievalResult
from deepresearch_agent.config.settings import CLAIM_CONTEXT_ENABLED, CLAIM_NLI_MODEL_DIR, CLAIM_RETRIEVAL_MODEL_DIR
from deepresearch_agent.harness.claims import CITATION
from deepresearch_agent.harness.contracts import SourceMode
from deepresearch_agent.harness.evidence import EvidenceLedger
from deepresearch_agent.harness.local_nli import get_inference
from deepresearch_agent.harness.local_retrieval import get_encoder
from deepresearch_agent.harness.report_safety import add_inline_citations
from deepresearch_agent.harness.verifiers.deterministic import DeterministicVerifiers
from deepresearch_agent.retrieval.web_utils import content_hash, normalize_url, normalize_web_lines


def replay_web_excerpt(root: Path, row) -> str | None:
    """Simulate current web ingestion from a local response, without modifying the ledger."""
    if row.source_mode != "web" or getattr(row, "provider", None) != "tavily":
        return None
    identifiers = (row.run_id, getattr(row, "tool_call_id", None))
    if not all(isinstance(part, str) and re.fullmatch(r"[\w-]+", part) for part in identifiers):
        return None
    try:
        path = (root / row.run_id / "tavily" / f"{row.tool_call_id}.json").resolve()
        if not path.is_relative_to(root) or path.stat().st_size > 20_000_000:
            return None
        data = json.loads(path.read_bytes())
        candidates = set()
        for result in data["results"]:
            body = result.get("raw_content") or result.get("content")
            if (isinstance(body, str) and body.strip() and content_hash(body) == row.content_hash
                    and normalize_url(result.get("url")) == row.source_id):
                candidates.add(normalize_web_lines(body)[:12000])
        # Different line layouts can share a whitespace-normalized page hash.
        if len(candidates) == 1:
            return candidates.pop()
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        pass
    return None


def replay(database: Path, mode: str, *, artifact_root: Path | None = None) -> dict:
    if artifact_root is not None:
        artifact_root = artifact_root.resolve()
        if mode != "excerpt" or not artifact_root.is_dir():
            raise ValueError("Use an existing artifact directory with --mode excerpt")
    infer = get_inference(CLAIM_NLI_MODEL_DIR)
    encoder = get_encoder(CLAIM_RETRIEVAL_MODEL_DIR)
    stats = dict(mode=mode, verifier="local_nli" if infer else "rules", reports=0, evidence=0,
                 context_enabled=bool(CLAIM_CONTEXT_ENABLED and infer), context_supported=0, context_eligible=0,
                 retrieval="multilingual_e5" if encoder else "lexical",
                 expanded=0, reconstructed=0, claims=0, supported=0, contradicted=0, insufficient=0,
                 any_supported=0, all_supported=0, invalid_snapshots=0)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        checkpoints = db.execute("""
            SELECT c.run_id, c.state_json FROM checkpoints c
            JOIN (SELECT run_id, MAX(version) AS version FROM checkpoints
                  WHERE stage='completed' GROUP BY run_id) last USING (run_id, version)
        """)
        for run_id, state_json in checkpoints:
            try:
                state = json.loads(state_json)
                if state["workflow_mode"] != "deep_research":
                    continue
                source = SourceMode(state["source_mode"])
                report = state["report"]
                results = [RetrievalResult.from_dict(item) for item in state["workflow_state"]["results"]]
                if not isinstance(report, str):
                    raise ValueError("Missing report")
            except (KeyError, TypeError, ValueError, AttributeError):
                stats["invalid_snapshots"] += 1
                continue
            rows = [SimpleNamespace(**row) for row in db.execute(
                "SELECT * FROM evidence WHERE run_id=? AND invalidated_at IS NULL ORDER BY rowid", (run_id,),
            )]
            evidence = EvidenceLedger.verification_rows(rows, [] if mode == "summary" else results)
            if artifact_root is not None:
                for row, item in zip(rows, evidence):
                    excerpt = replay_web_excerpt(artifact_root, row)
                    if excerpt:
                        item["summary"] = EvidenceLedger.verification_text(excerpt)
                        item["context_eligible"] = True
                        stats["reconstructed"] += 1
            stats["reports"] += 1
            stats["evidence"] += len(rows)
            eligible = {item["evidence_id"] for item in evidence if item["context_eligible"]}
            stats["context_eligible"] += len(eligible)
            stats["expanded"] += sum(len(item["summary"]) > len(row.summary) for row, item in zip(rows, evidence))
            if mode != "existing":
                draft = re.sub(r" *" + CITATION.pattern, "", report)
                report = add_inline_citations(
                    draft, {item["evidence_id"]: item["summary"] for item in evidence},
                    context_ids=eligible,
                )
            verifier = DeterministicVerifiers(run_id=run_id, source_mode=source, report=report, evidence=evidence)
            check = verifier.claim_support(infer, encoder=encoder, use_context=CLAIM_CONTEXT_ENABLED)
            actual = check.observed["actual"]
            stats["any_supported"] += int(actual["supported"] > 0)
            stats["all_supported"] += int(check.passed)
            for key in ("claims", "supported", "contradicted", "insufficient", "context_supported"):
                stats[key] += actual[key]
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Local SQLite file, opened in read-only mode")
    parser.add_argument("--artifact-root", type=Path,
                        help="Simulate current web excerpts from local Tavily responses in excerpt mode")
    parser.add_argument("--mode", choices=["existing", "summary", "excerpt"], default="excerpt",
                        help="Keep existing IDs or replace them using previews or verified excerpts")
    args = parser.parse_args()
    print(json.dumps(replay(args.database, args.mode, artifact_root=args.artifact_root), indent=2))
