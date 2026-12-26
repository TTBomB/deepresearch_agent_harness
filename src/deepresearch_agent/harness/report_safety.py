"""User-facing report sanitization and citation placement helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from .claims import CITATION, extract_claims
from .grounding import EvidenceIndex, suggested_ids

NO_MATCH = "现有证据不足，未找到可直接回答该问题的完整原文。"

_THINK = re.compile(r"<think\b[^>]*>.*?</think\s*>", re.I | re.S)
_UNCLOSED_THINK = re.compile(r"<think\b[^>]*>.*$", re.I | re.S)
_FORBIDDEN = re.compile(
    r"SYSTEM\s+CONTRACT|CURRENT\s+TASK|SELECTED\s+SKILL|TOOL\s+ALLOWLIST|"
    r"created_from_runs|verification_failures|#\s*系统契约|#\s*当前任务",
    re.I,
)


def sanitize_report(text: str | None) -> str:
    """Remove hidden reasoning and internal harness material from model output."""
    value = str(text or "").replace("\x00", "")
    value = _THINK.sub("", value)
    value = _UNCLOSED_THINK.sub("", value)
    lines = value.splitlines()
    cleaned: list[str] = []
    skipping_internal = False
    for line in lines:
        if _FORBIDDEN.search(line):
            skipping_internal = True
            continue
        if skipping_internal:
            # Resume only at an explicit, user-facing report section.
            if re.match(r"^#{1,3}\s+(研究报告|深度研究报告|结论|摘要|回答|要点|分析)", line.strip(), re.I):
                skipping_internal = False
            else:
                continue
        cleaned.append(line.rstrip())
    value = "\n".join(cleaned).strip()
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value


def has_internal_material(text: str | None) -> bool:
    value = str(text or "")
    return bool(re.search(r"<think\b", value, re.I) or _FORBIDDEN.search(value))


def _authority_key(item: Any) -> tuple[int, float]:
    metadata = getattr(item, "metadata", None)
    domain = str(getattr(metadata, "domain", "") or "").lower()
    extra = getattr(metadata, "extra", {}) or {}
    authority = int(extra.get("authority_rank") or 0)
    if not authority:
        authority = int(
            domain.startswith(("docs.", "help.", "developer."))
            or domain.endswith((".gov", ".gov.cn", ".edu", ".edu.cn"))
        )
    return authority, float(getattr(item, "score", 0.0) or 0.0)


def rank_evidence(items: Sequence[Any]) -> list[Any]:
    """Prefer official/documentation domains, then provider relevance score."""
    return sorted(items, key=_authority_key, reverse=True)


def citation_evidence_ids(items: Sequence[Any], *, limit: int = 5) -> list[str]:
    """Use the strongest authority tier for citations instead of mixing weaker pages."""
    ranked = rank_evidence(items)
    if not ranked:
        return []
    strongest = _authority_key(ranked[0])[0]
    selected = [item for item in ranked if _authority_key(item)[0] == strongest] if strongest else ranked
    return [str(getattr(item, "result_id", "")) for item in selected[:limit] if getattr(item, "result_id", None)]


def add_inline_citations(text: str, evidence: Mapping[str, str], *, context_ids: set[str] | None = None) -> str:
    """Fill missing references from supporting passages. Keep explicit IDs for audit."""
    from deepresearch_agent.config.settings import CLAIM_CONTEXT_ENABLED, CLAIM_NLI_MODEL_DIR, CLAIM_RETRIEVAL_MODEL_DIR
    from .local_nli import get_inference
    from .local_retrieval import get_encoder

    if not isinstance(evidence, Mapping) or not evidence:
        return text.strip()
    sources = {key: value for key, value in evidence.items() if CITATION.fullmatch(f"[{key}]")}
    index = EvidenceIndex(
        sources, get_inference(CLAIM_NLI_MODEL_DIR), encoder=get_encoder(CLAIM_RETRIEVAL_MODEL_DIR),
        use_context=CLAIM_CONTEXT_ENABLED, context_ids=context_ids,
    )
    lines = text.splitlines()
    # Work backwards so each offset stays valid as citations are inserted.
    for claim in reversed(extract_claims(text)):
        # An identical sentence on a source page must not turn our abstention into a verified answer.
        if claim.citations or claim.text == NO_MATCH.rstrip("。"):
            continue
        chosen = suggested_ids(index.match(claim, suggest=True))
        if chosen:
            refs = " ".join(f"[{key}]" for key in chosen)
            line = lines[claim.line - 1]
            lines[claim.line - 1] = f"{line[:claim.end]} {refs}{line[claim.end:]}"
    return "\n".join(lines).strip()


__all__ = ["add_inline_citations", "citation_evidence_ids", "has_internal_material", "rank_evidence", "sanitize_report"]
