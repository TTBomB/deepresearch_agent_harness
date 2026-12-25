"""Read original chunks via explicit MENTIONS edges, with no model or plugins."""
from __future__ import annotations

from typing import Any

from neo4j import GraphDatabase, Query, READ_ACCESS

from deepresearch_agent.agents.multi_agent.core.retrieval_result import RetrievalMetadata, RetrievalResult


MENTIONS = """
MATCH (entity:__Entity__)
WITH entity, trim(toString(entity.id)) AS name
WHERE size(name) >= 2 AND toLower($query) CONTAINS toLower(name)
MATCH (chunk:__Chunk__)-[:MENTIONS]->(entity)
WHERE chunk.id IS NOT NULL AND trim(chunk.text) <> ''
WITH DISTINCT chunk, name ORDER BY name
WITH chunk, collect(name) AS matches, max(size(name)) AS longest
ORDER BY size(matches) DESC, longest DESC, toString(chunk.id), chunk.text
LIMIT $limit
RETURN toString(chunk.id) AS source_id, chunk.text AS body, matches
"""


class Neo4jMentionSearch:
    def __init__(self, strategy: str):
        self.strategy = strategy

    def structured_search(self, payload: dict[str, Any]) -> dict:
        from deepresearch_agent.config.settings import NEO4J_PASSWORD, NEO4J_URI, NEO4J_USERNAME

        query = str(payload.get("query") or "").strip()
        limit = min(int(payload["top_k"]), 100)
        if not query or limit <= 0:
            return {"retrieval_results": []}
        if not all((NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD)):
            raise ValueError("Neo4j 实体检索需要配置 NEO4J_URI、NEO4J_USERNAME 和 NEO4J_PASSWORD")
        with GraphDatabase.driver(
            NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD),
            connection_timeout=5, connection_acquisition_timeout=10, max_transaction_retry_time=0,
        ) as driver, driver.session(default_access_mode=READ_ACCESS) as session:
            records = session.run(Query(MENTIONS, timeout=10), {"query": query, "limit": limit})
            results = [
                RetrievalResult(
                    granularity="Chunk", evidence=row["body"], source=self.strategy,
                    metadata=RetrievalMetadata(
                        source_id=row["source_id"], source_type="chunk", hop_count=1,
                        extra={"backend": "neo4j_mentions", "matched_entities": row["matches"]},
                    ),
                )
                for row in records
            ]
        return {"retrieval_results": results}
