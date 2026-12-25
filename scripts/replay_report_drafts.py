"""Simulate the compact writer on saved questions. No external APIs or raw text output."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from scripts.evaluate_report_evidence import compact
from scripts.replay_claim_grounding import replay_web_excerpt
from deepresearch_agent.harness.claims import extract_claims
from deepresearch_agent.harness.grounding import EvidenceIndex


def replay(database: Path, artifact_root: Path) -> dict:
    root = artifact_root.resolve(strict=True)
    stats = Counter(reports=0, sources=0, reconstructed=0, with_citations=0, statements=0, supported=0)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for run_id, raw in db.execute("""
            SELECT c.run_id, c.state_json FROM checkpoints c JOIN (
                SELECT run_id, MAX(version) AS version FROM checkpoints WHERE stage='completed' GROUP BY run_id
            ) last USING (run_id, version)
        """):
            state = json.loads(raw)
            if state["workflow_mode"] != "deep_research" or state["source_mode"] != "web":
                continue
            question = state.get("resolved_query") or state["original_query"]
            sources = {}
            for record in db.execute("""
                SELECT * FROM evidence WHERE run_id=? AND invalidated_at IS NULL ORDER BY rowid
            """, (run_id,)):
                row = SimpleNamespace(**record)
                excerpt = replay_web_excerpt(root, row)
                stats["reconstructed"] += int(bool(excerpt))
                sources[row.evidence_id] = excerpt or row.summary
            report = compact(question, sources)
            claims = extract_claims(report)
            stats["reports"] += 1
            stats["sources"] += len(sources)
            stats["with_citations"] += int(any(c.citations for c in claims))
            stats["statements"] += len(claims)
            stats["supported"] += EvidenceIndex(sources).verify(claims)["supported"]
    return dict(stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("artifact_root", type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(args.database, args.artifact_root), indent=2))
