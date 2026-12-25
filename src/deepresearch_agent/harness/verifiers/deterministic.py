from __future__ import annotations

import json
import re
from typing import Any

from deepresearch_agent.harness.claims import CITATION as _CITATION, extract_claims
from deepresearch_agent.harness.contracts import ContractCheckData, SourceMode
from deepresearch_agent.harness.grounding import EvidenceIndex, Inference
from deepresearch_agent.harness.local_retrieval import Encoder
from deepresearch_agent.harness.report_safety import has_internal_material


class DeterministicVerifiers:
    version = "1.0"

    def __init__(self, *, run_id: str, source_mode: SourceMode, report: str, evidence: list[Any]):
        self.run_id = run_id
        self.source_mode = source_mode
        self.report = report or ""
        self.evidence = evidence
        self.claims = extract_claims(self.report)
        self._by_id = {
            str(self._get(item, "evidence_id", "")): item for item in evidence
            if self._get(item, "run_id", run_id) == run_id
        }

    @staticmethod
    def _get(item: Any, key: str, default: Any = None) -> Any:
        if isinstance(item, dict):
            return item.get(key, default)
        return getattr(item, key, default)

    def _check(self, kind: str, passed: bool, *, expected: Any, observed: Any, explanation: str, required: bool = True, threshold: float | None = None) -> ContractCheckData:
        return ContractCheckData(
            check_id=f"contract_{self.run_id}_{kind}", run_id=self.run_id, kind=kind,
            required=required, threshold=threshold, verifier="deterministic", verifier_version=self.version,
            passed=passed, observed={"expected": expected, "actual": observed}, explanation=explanation,
        )

    def source_match(self) -> ContractCheckData:
        raw_modes = [self._get(item, "source_mode", "") for item in self.evidence]
        modes = [mode.value if hasattr(mode, "value") else str(mode) for mode in raw_modes]
        passed = all(mode == self.source_mode.value for mode in modes)
        return self._check("source_match", passed, expected=self.source_mode.value, observed=modes, explanation="全部证据必须匹配冻结的 Run source_mode")

    def min_evidence(self, minimum: int) -> ContractCheckData:
        count = len(self.evidence)
        return self._check("min_evidence", count >= minimum, expected=minimum, observed=count, threshold=float(minimum), explanation="有效 Evidence Ledger 记录数量")

    def citation_integrity(self) -> ContractCheckData:
        citations = _CITATION.findall(self.report)
        missing = sorted({citation for citation in citations if citation not in self._by_id})
        uncited = [claim.text[:160] for claim in self.claims if not claim.citations]
        passed = bool(citations) and not missing and not uncited
        return self._check("citation_integrity", passed, expected="每条实质性主张就近引用当前 Run 证据", observed={"citations": citations, "missing": missing, "uncited_claims": uncited}, explanation="解析稳定 evidence_id 并检查主张附近引用")

    def required_section(self, required_sections: list[str]) -> ContractCheckData:
        headings = [match.group(1).strip() for match in re.finditer(r"(?m)^#{1,4}\s+(.+?)\s*$", self.report)]
        missing = [name for name in required_sections if not any(name.lower() in heading.lower() for heading in headings)]
        passed = bool(headings) and not missing and not has_internal_material(self.report)
        return self._check("required_section", passed, expected=required_sections or "至少一个非空 Markdown 标题", observed={"headings": headings, "missing": missing}, explanation="报告必需章节存在且非空")

    def claim_support(self, infer: Inference | None = None, *, encoder: Encoder | None = None,
                      use_context: bool = False) -> ContractCheckData:
        sources = {key: str(self._get(item, "summary") or "") for key, item in self._by_id.items()}
        # Ledger previews fold line breaks. Only hash-checked excerpts retain
        # the original adjacency information required by the context check.
        verified = {key for key, row in self._by_id.items() if self._get(row, "verified_excerpt") is True}
        result = EvidenceIndex(sources, infer, encoder=encoder, use_context=use_context,
                               context_ids=verified).verify(self.claims)
        check = self._check(
            "claim_support", bool(self.claims) and result["supported"] == len(self.claims),
            expected="逐条核对主张与所引证据，存在明确冲突或证据不足时不通过",
            observed=result, explanation=(
                f"共 {len(self.claims)} 条主张，支持 {result['supported']} 条，"
                f"冲突 {result['contradicted']} 条，证据不足 {result['insufficient']} 条"
            ),
        )
        check.verifier = "claim_" + result["mode"]
        check.verifier_version = "2.2" if result["context_enabled"] else "2.1" if encoder else "2.0"
        return check

    def report_consistency(self, consistency_passed: bool | None) -> ContractCheckData:
        passed = consistency_passed is True and bool(self.report.strip()) and not has_internal_material(self.report)
        return self._check("report_consistency", passed, expected=True, observed=consistency_passed, explanation="现有 ConsistencyChecker 未报告失败；未配置 LLM 检查时保守依赖确定性检查")

    def source_diversity(self) -> ContractCheckData:
        sources = set()
        cited = set(_CITATION.findall(self.report))
        for item in self.evidence:
            if str(self._get(item, "evidence_id", "")) not in cited:
                continue
            source_id = str(self._get(item, "source_id", ""))
            metadata = self._get(item, "metadata_json", "{}")
            if self.source_mode is SourceMode.WEB:
                try:
                    payload = metadata if isinstance(metadata, dict) else json.loads(metadata or "{}")
                except (TypeError, ValueError):
                    payload = {}
                sources.add(str(payload.get("domain") or source_id))
            else:
                sources.add(source_id)
        sources.discard("")
        limitation = bool(re.search(r"局限|限制|single[- ]source|limited", self.report, re.I))
        passed = len(sources) >= 2 or (bool(sources) and limitation)
        return self._check("source_diversity", passed, expected="至少两个独立来源，或明确披露单一来源局限", observed={"sources": sorted(sources), "limitation_disclosed": limitation}, explanation="来源不足不得伪造多样性")

    def evidence_card_coverage(self, coverage: dict[str, Any]) -> ContractCheckData:
        ledger_ids = set(coverage.get("ledger_ids") or [])
        card_ids = set(coverage.get("card_ids") or [])
        routed_ids = set(coverage.get("routed_ids") or [])
        processed_ids = set(coverage.get("processed_ids") or [])
        annex_ids = set(coverage.get("annex_ids") or [])
        missing = {
            "cards": sorted(ledger_ids - card_ids),
            "routed": sorted(ledger_ids - routed_ids),
            "processed": sorted(ledger_ids - processed_ids),
            "annex": sorted(ledger_ids - annex_ids),
        }
        exact_sets = (
            ledger_ids == card_ids == routed_ids == processed_ids == annex_ids
        )
        reported_card_count = int(coverage.get("card_count", len(card_ids)) or 0)
        passed = (
            bool(ledger_ids)
            and exact_sets
            and reported_card_count == len(ledger_ids)
            and all(not values for values in missing.values())
        )
        return self._check(
            "evidence_card_coverage",
            passed,
            expected="Ledger/Card/路由/处理/结构化证据索引的 Evidence ID 集合完全一致",
            observed={
                "ledger_count": len(ledger_ids),
                "card_count": reported_card_count,
                "unique_card_count": len(card_ids),
                "routed_count": len(routed_ids),
                "processed_count": len(processed_ids),
                "annex_count": len(annex_ids),
                "missing_by_stage": missing,
            },
            explanation="全量 Evidence Card 保存在结构化证据台账中；正文只需引用支撑结论的证据",
        )
