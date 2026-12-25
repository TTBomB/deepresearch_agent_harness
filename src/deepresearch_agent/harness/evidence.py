"""Run-scoped Evidence Ledger bridge from provider results to persistence."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Iterable, Optional

from deepresearch_agent.agents.multi_agent.core.retrieval_result import RetrievalResult
from deepresearch_agent.harness.contracts import EvidenceData, SourceMode
from deepresearch_agent.persistence.models import EvidenceModel
from deepresearch_agent.persistence.repositories.trajectory import EvidenceRepository


class EvidenceLedger:
    def __init__(self, repository: Optional[EvidenceRepository] = None):
        self._repository = repository

    @staticmethod
    def id_for(run_id: str, result: RetrievalResult) -> str:
        """Compute the final citation ID without mutating a provider result."""
        digest = result.metadata.content_hash or hashlib.sha256(str(result.evidence).encode("utf-8")).hexdigest()
        identity = f"{run_id}:{SourceMode(result.source_mode).value}:{result.metadata.source_id}:{digest}"
        return "ev_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]

    def assign(
        self,
        *,
        run_id: str,
        task_id: Optional[str],
        tool_call_id: Optional[str],
        provider: str,
        results: Iterable[RetrievalResult],
    ) -> list[tuple[RetrievalResult, EvidenceData]]:
        assigned: list[tuple[RetrievalResult, EvidenceData]] = []
        for result in results:
            mode = SourceMode(result.source_mode)
            source_id = result.metadata.source_id
            # Providers may hash a whole page but return only a bounded excerpt.
            # Bind the exact excerpt separately without changing stable evidence IDs.
            excerpt_hash = hashlib.sha256(str(result.evidence).encode("utf-8")).hexdigest()
            digest = result.metadata.content_hash or excerpt_hash
            result.metadata.content_hash = digest
            evidence_id = self.id_for(run_id, result)
            result.result_id = evidence_id
            result.metadata.extra.update({
                "run_id": run_id,
                "task_id": task_id,
                "tool_call_id": tool_call_id,
                "provider": provider,
                "excerpt_sha256": excerpt_hash,
            })
            artifact_id = result.metadata.extra.get("artifact_id")
            data = EvidenceData(
                evidence_id=evidence_id,
                run_id=run_id,
                task_id=task_id,
                tool_call_id=tool_call_id,
                source_mode=mode,
                provider=provider,
                source_id=source_id,
                title=result.metadata.title,
                summary=self.summary(result.evidence),
                content_hash=digest,
                artifact_id=str(artifact_id) if artifact_id else None,
                score=result.score,
            )
            assigned.append((result, data))
        return assigned

    async def record_results(
        self,
        *,
        run_id: str,
        task_id: Optional[str],
        tool_call_id: Optional[str],
        provider: str,
        results: Iterable[RetrievalResult],
    ) -> list[EvidenceData]:
        assigned = self.assign(
            run_id=run_id, task_id=task_id, tool_call_id=tool_call_id,
            provider=provider, results=results,
        )
        return await self.persist_assigned(assigned)

    async def persist_assigned(self, assigned: list[tuple[RetrievalResult, EvidenceData]]) -> list[EvidenceData]:
        saved = [data for _, data in assigned]
        if self._repository is None:
            return saved
        for result, data in assigned:
            await self._repository.upsert(data, metadata=result.metadata.model_dump(mode="json"))
        return saved

    @staticmethod
    def verification_text(value: object) -> str:
        """Keep the provider's line boundaries so numbers cannot cross paragraphs."""
        text = str(value or "")[:12000]
        return "\n".join(EvidenceLedger.summary(line, limit=12000) for line in text.splitlines())

    @staticmethod
    def preserves_boundaries(source_mode: str, extra: dict) -> bool:
        # Older web checkpoints flattened paragraphs BEFORE hashing the
        # excerpt. Matching the hash cannot restore those missing boundaries.
        return source_mode != SourceMode.WEB.value or extra.get("line_breaks_preserved") is True

    @staticmethod
    def verification_rows(rows: list[EvidenceModel], results: Iterable[RetrievalResult]) -> list[dict]:
        """Expand only matching ledger rows. Never write excerpts back to the database."""
        available = {item.result_id: item for item in results}
        expanded = []
        for row in rows:
            text = row.summary
            context_eligible = False
            item = available.get(row.evidence_id)
            if item and item.metadata.source_id == row.source_id and item.source_mode == row.source_mode:
                try:
                    extra = json.loads(row.metadata_json or "{}").get("extra") or {}
                    expected = extra.get("excerpt_sha256") or row.content_hash
                except (AttributeError, TypeError, ValueError):
                    expected = None
                if hashlib.sha256(str(item.evidence).encode("utf-8")).hexdigest() == expected:
                    text = EvidenceLedger.verification_text(item.evidence)
                    context_eligible = EvidenceLedger.preserves_boundaries(row.source_mode, extra)
            expanded.append({
                "run_id": row.run_id, "evidence_id": row.evidence_id,
                "source_id": row.source_id, "source_mode": row.source_mode,
                "metadata_json": row.metadata_json, "summary": text, "context_eligible": context_eligible,
            })
        return expanded

    @staticmethod
    def summary(value: object, *, limit: int = 1200) -> str:
        """Produce a compact, readable evidence preview; raw content stays in artifacts."""
        text = str(value or "")
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"(?m)^\s*(登录|注册|导航|首页|菜单|Cookie|隐私|广告).*$", "", text, flags=re.I)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:limit] + ("…" if len(text) > limit else "")


__all__ = ["EvidenceLedger"]
