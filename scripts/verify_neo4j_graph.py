"""Run one real graph-to-citation check in a fresh, disposable Community instance."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from neo4j import GraphDatabase
from neo4j.exceptions import ServiceUnavailable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))


@contextmanager
def temporary_server(distribution: Path, java: str):
    """Use only the distribution's jars and logging templates. Never open its store."""
    libraries = distribution.resolve() / "lib"
    if not (libraries / "neo4j-5.22.0.jar").is_file():
        raise ValueError("Expected the unpacked Neo4j Community 5.22.0 directory")
    with tempfile.TemporaryDirectory(prefix="graph-check-") as directory:
        home = Path(directory)
        conf = home / "conf"
        conf.mkdir()
        for name in ("user-logs.xml", "server-logs.xml"):
            shutil.copyfile(distribution / "conf" / name, conf / name)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            address = f"127.0.0.1:{sock.getsockname()[1]}"
        (conf / "neo4j.conf").write_text(
            "server.default_listen_address=127.0.0.1\n"
            "server.http.enabled=false\nserver.https.enabled=false\n"
            "dbms.security.auth_enabled=true\ndbms.usage_report.enabled=false\n"
            "server.memory.pagecache.size=64m\nserver.bolt.enabled=true\n"
            f"server.bolt.listen_address={address}\nserver.bolt.advertised_address={address}\n",
            encoding="utf-8",
        )
        command = [
            java, "-Xms128m", "-Xmx384m",
            *[f"--add-opens=java.base/{name}=ALL-UNNAMED" for name in ("java.nio", "java.io", "sun.nio.ch")],
            "-cp", str(libraries / "*"),
        ]
        env = {**os.environ, "NEO4J_HOME": directory, "NEO4J_CONF": str(conf)}
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        password = "Graph-" + secrets.token_urlsafe(32)
        # Do not include the bootstrap command or ephemeral password in errors.
        admin = subprocess.run(
            [*command, "org.neo4j.cli.AdminTool", "dbms", "set-initial-password", password,
             "--require-password-change=false"],
            env=env, cwd=directory, capture_output=True, creationflags=flags,
        )
        if admin.returncode:
            raise RuntimeError(admin.stderr.decode(errors="replace").replace(password, "***")[-1500:])
        uri = f"bolt://{address}"
        with (home / "console.log").open("w+b") as log:
            process = subprocess.Popen(
                [*command, "org.neo4j.server.CommunityEntryPoint",
                 f"--home-dir={home}", f"--config-dir={conf}"],
                env=env, cwd=directory, stdout=log, stderr=subprocess.STDOUT, creationflags=flags,
            )
            try:
                with GraphDatabase.driver(uri, auth=("neo4j", password), connection_timeout=1,
                                          max_transaction_retry_time=0) as driver:
                    deadline = time.monotonic() + 60
                    while process.poll() is None and time.monotonic() < deadline:
                        try:
                            driver.verify_connectivity()
                            break
                        except ServiceUnavailable:
                            time.sleep(0.35)
                    else:
                        log.seek(0)
                        raise RuntimeError(log.read().decode(errors="replace")[-1500:] or "Neo4j unavailable")
                    yield driver, uri, password
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


async def check_graph(driver, uri: str, password: str) -> dict:
    # Import the app only after selecting the temporary server. No API keys required.
    os.environ.update(
        NEO4J_URI=uri, NEO4J_USERNAME="neo4j", NEO4J_PASSWORD=password,
        GRAPHRAG_NATIVE_MENTIONS="true", CLAIM_RETRIEVAL_MODEL_DIR="", CLAIM_NLI_MODEL_DIR="",
        TAVILY_API_KEY="", LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false",
    )
    from deepresearch_agent.agents.multi_agent.core.execution_record import ExecutionRecord, ToolCall
    from deepresearch_agent.harness.contracts import ContractEvaluator, SourceMode
    from deepresearch_agent.harness.evidence import EvidenceLedger
    from deepresearch_agent.harness.run_context import RunContext
    from deepresearch_agent.harness.workflow import PlanExecuteReportDriver
    from deepresearch_agent.retrieval.base import SearchFilters, ToolCallContext
    from deepresearch_agent.retrieval.router import create_default_router

    query = "北岸图书馆的闭馆时间是什么？"
    fact = "北岸图书馆每周二全天闭馆。"
    provider = create_default_router().for_mode("graphrag")
    context = ToolCallContext("run_graph", SourceMode.GRAPHRAG, "task_graph", "tool_graph")

    async def search(question):
        return await provider.search(
            question, top_k=5, search_depth="basic", filters=SearchFilters(), call_context=context,
        )

    with driver.session(database="neo4j") as db:
        version = db.run("CALL dbms.components() YIELD versions RETURN versions[0]").single()[0]
        db.run("""
            CREATE (n:__Entity__ {id:'北岸图书馆'}), (s:__Entity__ {id:'南岸图书馆'}),
                   (:__Chunk__ {id:'north', text:$fact})-[:MENTIONS]->(n),
                   (:__Chunk__ {id:'south', text:'南岸图书馆每周三全天闭馆。'})-[:MENTIONS]->(s),
                   (:__Chunk__ {id:'unlinked', text:'北岸图书馆每周六全天闭馆。'})
        """, fact=fact).consume()
        found = await search(query)
        if [r.metadata.source_id for r in found] != ["north"] or found[0].evidence != fact:
            raise RuntimeError("The linked chunk should be the only result")
        if await search("西岸图书馆的闭馆时间是什么？"):
            raise RuntimeError("Unexpected entity match")
        db.run("MATCH (:__Chunk__ {id:'north'})-[r:MENTIONS]->() DELETE r").consume()
        if await search(query):
            raise RuntimeError("Unlinked chunk was still returned")

    assigned = EvidenceLedger().assign(
        run_id=context.run_id, task_id=context.task_id, tool_call_id=context.tool_call_id,
        provider=provider.provider_name, results=found,
    )
    run = RunContext(
        run_id=context.run_id, session_id="session_graph", trigger_message_id="msg_graph",
        source_mode=context.source_mode, workflow_mode="plan_execute_report", status="reporting",
        original_query=query,
    )
    workflow = PlanExecuteReportDriver(run, None)
    workflow.state.execution_records.append(ExecutionRecord(
        session_id=run.session_id, task_id=context.task_id, worker_type="retrieval",
        tool_calls=[ToolCall(tool_name=found[0].source, tool_call_id=context.tool_call_id, args={"query": query})],
        evidence=found,
    ))
    workflow.report_result = workflow._build_compact_report()
    report = workflow.report_result.final_report
    ledger = [entry for _, entry in assigned]

    async def verify(body):
        return await ContractEvaluator().evaluate(
            run_id=context.run_id, source_mode=context.source_mode, report=body,
            evidence=ledger, consistency_passed=workflow.report_consistency(),
        )

    verdict = await verify(report)
    if not verdict.passed or f"[{ledger[0].evidence_id}]" not in report or fact.rstrip("。") not in report:
        raise RuntimeError(f"Graph citation check failed: {verdict.failures}")
    tampered = await verify(report.replace("周二", "周五"))
    if "claim_support" not in tampered.failures:
        raise RuntimeError("An unsupported date passed claim verification")
    return {"neo4j": version, "linked": len(found), "unknown": 0, "after_unlink": 0,
            "citation_verified": True, "tampered_rejected": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--distribution", required=True, type=Path)
    parser.add_argument("--java", default="java")
    args = parser.parse_args()
    with temporary_server(args.distribution, args.java) as connection:
        result = asyncio.run(check_graph(*connection))
    print(json.dumps(result, ensure_ascii=False))
