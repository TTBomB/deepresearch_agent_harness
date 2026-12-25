"""The opt-in graph backend stays local and preserves the caller's search bounds."""
from unittest.mock import MagicMock

import pytest
from neo4j import READ_ACCESS

from deepresearch_agent.config import settings
from deepresearch_agent.harness.contracts import SourceMode
from deepresearch_agent.retrieval.base import SearchFilters, ToolCallContext
from deepresearch_agent.retrieval.neo4j_mentions import GraphDatabase, Neo4jMentionSearch
from deepresearch_agent.retrieval.router import create_default_router


@pytest.mark.asyncio
@pytest.mark.parametrize("strategy", [None, "local_search"])
async def test_router_uses_read_session_with_bound_parameters(monkeypatch, strategy):
    monkeypatch.setattr(settings, "GRAPHRAG_NATIVE_MENTIONS", True)
    monkeypatch.setattr(settings, "NEO4J_URI", "bolt://localhost:7687")
    monkeypatch.setattr(settings, "NEO4J_USERNAME", "test")
    monkeypatch.setattr(settings, "NEO4J_PASSWORD", "fixture")
    factory = MagicMock()
    monkeypatch.setattr(GraphDatabase, "driver", factory)
    driver = factory.return_value.__enter__.return_value
    session = driver.session.return_value.__enter__.return_value
    session.run.return_value = [
        {"source_id": "doc-7", "body": "北岸图书馆每周二闭馆。", "matches": ["北岸图书馆"]}
    ]
    provider = create_default_router().for_mode("graphrag")
    factory.assert_not_called()
    question = "北岸图书馆的闭馆时间？ '"
    results = await provider.search(
        question, top_k=2, search_depth="basic",
        filters=SearchFilters(strategy=strategy, extra={"query": "南岸", "top_k": 90}),
        call_context=ToolCallContext("run", SourceMode.GRAPHRAG),
    )
    driver.session.assert_called_once_with(default_access_mode=READ_ACCESS)
    cypher, parameters = session.run.call_args.args
    assert question not in str(cypher) and cypher.timeout == 10
    assert parameters == {"query": question, "limit": 2}
    assert results[0].source == (strategy or "hybrid_search")
    assert results[0].metadata.source_id == "doc-7"
    assert results[0].metadata.extra["matched_entities"] == ["北岸图书馆"]
    assert results[0].metadata.extra["backend"] == "neo4j_mentions"
    driver.session.return_value.__exit__.assert_called_once()
    factory.return_value.__exit__.assert_called_once()


@pytest.mark.asyncio
async def test_unregistered_strategy_never_calls_external_tools(monkeypatch):
    monkeypatch.setattr(settings, "GRAPHRAG_NATIVE_MENTIONS", True)
    provider = create_default_router().for_mode("graphrag")
    with pytest.raises(KeyError, match="global_search"):
        await provider.search(
            "北岸图书馆", top_k=1, search_depth="basic", filters=SearchFilters(strategy="global_search"),
            call_context=ToolCallContext("run", SourceMode.GRAPHRAG),
        )


def test_empty_search_and_missing_configuration_do_not_connect(monkeypatch):
    monkeypatch.setattr(settings, "NEO4J_PASSWORD", "")
    tool = Neo4jMentionSearch("local_search")
    assert not tool.structured_search({"query": " ", "top_k": 10})["retrieval_results"]
    assert not tool.structured_search({"query": "text", "top_k": 0})["retrieval_results"]
    with pytest.raises(ValueError, match="NEO4J_PASSWORD"):
        tool.structured_search({"query": "text", "top_k": 1})
