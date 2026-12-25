import json
import sqlite3
from contextlib import closing

from deepresearch_agent.agents.multi_agent.core.retrieval_result import RetrievalMetadata, RetrievalResult
from deepresearch_agent.harness.evidence import EvidenceLedger
from scripts.replay_claim_grounding import replay


def test_replay_reads_latest_completed_report_without_changing_it(tmp_path):
    db_path = tmp_path / "offline.db"
    fact = "测试车间用电量下降8%。"
    item = RetrievalResult(
        result_id="raw", granularity="Chunk", evidence="前文。" * 450 + fact, source_mode="graphrag",
        source="local_search", metadata=RetrievalMetadata(source_id="private-doc", source_type="chunk"),
    )
    [(_, row)] = EvidenceLedger().assign(
        run_id="run_private", task_id=None, tool_call_id=None, provider="local_search", results=[item],
    )
    state = {"workflow_mode": "deep_research", "source_mode": "graphrag", "report": "# 报告\n" + fact,
             "workflow_state": {"results": [item.model_dump(mode="json")]}}
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("CREATE TABLE checkpoints (run_id, version, stage, state_json)")
        db.execute("CREATE TABLE evidence (run_id, evidence_id, source_mode, source_id, summary, "
                   "content_hash, metadata_json, invalidated_at)")
        db.execute("INSERT INTO evidence VALUES (?, ?, ?, ?, ?, ?, ?, NULL)", (
            row.run_id, row.evidence_id, row.source_mode.value, row.source_id,
            row.summary, row.content_hash, item.metadata.model_dump_json(),
        ))
        db.executemany("INSERT INTO checkpoints VALUES (?, ?, ?, ?)", [
            (row.run_id, 1, "completed", "{}"), (row.run_id, 2, "completed", json.dumps(state)),
            (row.run_id, 3, "verifying", "{}"),
        ])
        db.commit()
    before = db_path.read_bytes()
    assert replay(db_path, "existing")["supported"] == 0
    assert replay(db_path, "summary")["supported"] == 0
    stats = replay(db_path, "excerpt")
    assert stats["reports"] == stats["expanded"] == stats["all_supported"] == 1
    assert stats["invalid_snapshots"] == 0
    assert "private" not in str(stats) and "测试车间" not in str(stats)
    assert db_path.read_bytes() == before
