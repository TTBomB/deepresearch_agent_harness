"""Match a claim to bounded passages. Similarity ranks candidates; it is not an NLI score."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from .claims import Claim, chunks, clean

Inference = Callable[[str, str], tuple[str, float]]
_UP = re.compile(r"增长|增加|上涨|上升|提高|提升|攀升|上调|增至|\b(?:rose|risen|rise[sn]?|grew|grow[ns]?|increas(?:e[ds]?|ing)|up)\b")
_DOWN = re.compile(r"下降|减少|降低|下跌|下滑|下调|削减|降至|\b(?:fell|fallen|falls?|declin(?:e[ds]?|ing)|decreas(?:e[ds]?|ing)|dropped|down)\b")
_NEGATIVE = re.compile(r"没有|并未|并非|尚未|无法|不能|禁止|未(?!来)|不(?!仅|但|同|断|足)|\b(?:not|never|cannot|without|no)\b|n't\b")
_VALUE = re.compile(
    r"(?<![a-z0-9])([+\-−]?\d+(?:,\d{3})*(?:\.\d+)?)\s*"
    r"(个百分点|%|percent(?:age points?)?\b|万亿元|亿元|万元|亿|万|元|美元|年|月|日|天|小时|分钟|毫秒|秒|人|次|吨|公里|千米|米|千克|克|gb\b|mb\b|km\b|kg\b|ms\b|hours?\b)?"
)
_SYNONYMS = (
    (re.compile(r"营业收入|营业额|营收|\brevenues?\b"), " 营收 "),
    (re.compile(r"净利润|净利(?!润)|\bnet profit\b"), " 净利 "),
    (re.compile(r"同比|较上年同期|与去年同期相比|\byear[- ]on[- ]year\b"), " 同比 "),
)
_TERMS = re.compile(r"[一-鿿]+|[a-z][a-z0-9]*")
_STOP = {"the", "of", "an", "to", "is", "in", "and", "for", "on", "by", "it", "was", "are", "at", "has", "that", "this", "from", "with", "公司", "同比", "本次", "研究", "结果", "显示", "数据", "报告", "表明", "根据"}


@dataclass(frozen=True)
class Passage:
    text: str
    normalized: str
    terms: frozenset[str]
    values: frozenset[tuple[Decimal, str]]
    direction: int
    negated: bool


@dataclass(frozen=True)
class Match:
    evidence_id: str
    verdict: str
    reason: str
    score: float


def _passage(text: str) -> Passage:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    for pattern, replacement in _SYNONYMS:
        normalized = pattern.sub(replacement, normalized)
    normalized = " ".join(normalized.split())
    values = set()
    for number, unit in _VALUE.findall(normalized):
        unit = {"percent": "%", "percentage points": "个百分点", "hours": "hour"}.get(unit, unit)
        values.add((Decimal(number.replace(",", "").replace("−", "-")), unit))
    up, down = bool(_UP.search(normalized)), bool(_DOWN.search(normalized))
    bare = _NEGATIVE.sub(" ", _DOWN.sub(" ", _UP.sub(" ", normalized)))
    terms = set()
    for word in _TERMS.findall(_VALUE.sub(" ", bare)):
        if word.isascii() or len(word) < 3:
            terms.add(word)
        else:
            terms.update(word[i:i + 2] for i in range(len(word) - 1))
    return Passage(text, normalized, frozenset(terms - _STOP), frozenset(values),
                   int(up) - int(down), bool(_NEGATIVE.search(normalized)))


def _overlap(claim: Passage, premise: Passage) -> float:
    if claim.normalized == premise.normalized:
        return 1.0
    return len(claim.terms & premise.terms) / max(1, len(claim.terms))


def _covered_words(claim: Passage, premise: Passage) -> bool:
    # A high bigram overlap can hide a different region, product or quantifier.
    # Allow reordered Chinese words only if the individual characters are present.
    for term in claim.terms - premise.terms:
        if term.isascii() or not all(char in premise.normalized for char in term):
            return False
    return True


def _check(claim: Passage, premise: Passage, overlap: float, infer: Inference | None) -> tuple[str, str, float]:
    if claim.normalized == premise.normalized:
        return "supported", "exact", 1.0
    # Never promote a number from a different sentence, or let a probabilistic
    # entailment override incompatible units, trends or polarity.
    missing = claim.values - premise.values
    if missing:
        if any(unit in {"年", "月", "日"} for _, unit in missing):
            return "insufficient", "missing_period", overlap
        same_unit = any(unit == other for _, unit in missing for _, other in premise.values)
        if overlap >= 0.5 and same_unit and _covered_words(claim, premise):
            return "contradicted", "value_mismatch", overlap
        return "insufficient", "missing_value_or_unit", overlap
    if overlap >= 0.5 or (not claim.terms and claim.values):
        if claim.direction * premise.direction < 0:
            return "contradicted", "opposite_direction", overlap
        if claim.negated != premise.negated:
            return "contradicted", "negation_mismatch", overlap
    if infer is not None:
        label, score = infer(premise.text, claim.text)
        if label == "contradiction" and score >= 0.55:
            return "contradicted", "nli_contradiction", score
        if label == "entailment" and score >= 0.65:
            return "supported", "nli_entailment", score
        return "insufficient", "nli_uncertain", score
    if claim.direction and claim.direction != premise.direction:
        return "insufficient", "missing_direction", overlap
    if (overlap >= 0.65 and _covered_words(claim, premise)
            and (len(claim.terms) >= 2 or claim.values or claim.normalized in premise.normalized)):
        return "supported", "text_overlap", overlap
    return "insufficient", "weak_overlap", overlap


class EvidenceIndex:
    """Index only the current Run's evidence. Never feed other claims into a pair."""

    def __init__(self, sources: Mapping[str, str], infer: Inference | None = None):
        self.infer = infer
        self.passages = {}
        for key, text in sources.items():
            parts = (clean(line[a:b]) for line in text.splitlines() for a, b in chunks(line))
            self.passages[key] = [_passage(part) for part in parts if part]

    def match(self, claim: Claim, *, suggest: bool = False) -> list[Match]:
        query = _passage(claim.text)
        ids = self.passages.keys() if suggest else claim.citations
        ranked = []
        for key in ids:
            candidates = self.passages.get(key)
            if not candidates:
                continue
            # Relevance comes first. A number shared with an unrelated passage
            # must not win over the sentence about the actual subject.
            best = max(candidates, key=lambda p: (
                _overlap(query, p), len(p.values & query.values), p.normalized == query.normalized,
            ))
            ranked.append((key, best, _overlap(query, best)))
        ranked.sort(key=lambda item: item[2], reverse=True)
        if suggest:
            ranked = ranked[:3]
        matches = []
        for key, premise, score in ranked:
            decision = _check(query, premise, score, self.infer)
            if decision[0] == "supported":
                # An exact quote must not mask another statement about the same
                # subject in this source. Check hard conflicts without a second model call.
                for other in self.passages[key]:
                    if other is premise or other.terms != premise.terms:
                        continue
                    alternative = _check(query, other, _overlap(query, other), None)
                    if alternative[0] == "contradicted":
                        decision = alternative
                        break
            matches.append(Match(key, *decision))
        return matches

    def verify(self, claims: list[Claim]) -> dict:
        failures = []
        counts = {"supported": 0, "contradicted": 0, "insufficient": 0}
        for index, claim in enumerate(claims):
            matches = self.match(claim)
            conflict = next((item for item in matches if item.verdict == "contradicted"), None)
            support = next((item for item in matches if item.verdict == "supported"), None)
            if support and not conflict:
                counts["supported"] += 1
                continue
            best = conflict or (matches[0] if matches else None)
            verdict = "contradicted" if conflict else "insufficient"
            counts[verdict] += 1
            if len(failures) < 20:
                failures.append({
                    "index": index, "line": claim.line, "claim": claim.text[:160], "verdict": verdict,
                    "citations": list(claim.citations[:8]),
                    "evidence_id": best.evidence_id if best else None,
                    "reason": best.reason if best else ("missing_text" if claim.citations else "uncited"),
                })
        return {"claims": len(claims), **counts, "failures": failures,
                "mode": "local_nli" if self.infer else "rules"}
