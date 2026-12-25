"""Match a claim to bounded passages. Similarity ranks candidates; it is not an NLI score."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from .claims import Claim, chunks, clean
from .contextual import Window, contextual_match
from .local_retrieval import Encoder, PassageRanker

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
    context_start: int | None = None
    context_outcome: str | None = None


def suggested_ids(matches: list[Match]) -> list[str]:
    """Do not pick a side if retrieved sources disagree."""
    if any(item.verdict == "contradicted" for item in matches):
        return []
    return [item.evidence_id for item in matches if item.verdict == "supported"][:2]


def _script(text: str) -> str | None:
    if re.search(r"[一-鿿]", text):
        return "han"
    if re.search(r"[a-zA-Z]{2,}", text):
        return "latin"
    return None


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

    def __init__(self, sources: Mapping[str, str], infer: Inference | None = None,
                 *, encoder: Encoder | None = None, use_context: bool = False,
                 context_ids: set[str] | None = None):
        self.infer = infer
        self.ranker = PassageRanker(encoder) if encoder else None
        self.use_context = use_context and infer is not None
        self.windows: dict[str, list[Window]] = {}
        self.passages = {}
        for key, text in sources.items():
            parts: list[Passage] = []
            windows: list[Window] = []
            enabled = self.use_context and (context_ids is None or key in context_ids)
            for line in text.splitlines():
                previous = None
                stops = "。！？.!?"
                for start, end in chunks(line):
                    raw = line[start:end].strip()
                    part = clean(raw)
                    if not part:
                        previous = None
                        continue
                    current = _passage(part)
                    complete = raw[-1] in stops and (not start or line[start - 1] in stops)
                    if enabled and previous is not None and complete:
                        gap = " " if line[start].isspace() else ""
                        windows.append(Window(len(parts), parts[-1], current, previous + gap + part + raw[-1]))
                    parts.append(current)
                    # A comma-separated measurement is not a sentence boundary.
                    previous = part + raw[-1] if complete else None
            self.passages[key] = parts
            if windows:
                self.windows[key] = windows

    def _rank(self, query: Passage, ids: tuple[str, ...], *, suggest: bool,
              semantic: bool) -> list[tuple[str, Passage]]:
        # Scope before encoding. A previously indexed document must never be
        # considered for a claim that explicitly cites a different source.
        scores = self.ranker.scores(
            query.text, (p.text for key in ids for p in self.passages.get(key, ())),
        ) if semantic and self.ranker else {}

        def priority(p: Passage) -> tuple[float, int, bool]:
            overlap = _overlap(query, p)
            if scores:
                # Keep a small lexical tie-breaker for shared names and terms.
                return scores[p.text] + 0.05 * overlap, 0, False
            return overlap, len(p.values & query.values), p.normalized == query.normalized

        ranked = [(key, max(self.passages[key], key=priority)) for key in ids if self.passages.get(key)]
        ranked.sort(key=lambda item: priority(item[1])[0], reverse=True)
        if not suggest:
            return ranked
        top = ranked[:3]
        if scores and len(ranked) > 3:
            # Same-script distractors can crowd out translated sources. Reserve
            # at most the last slot, without increasing the retrieval budget.
            script = _script(query.text)
            if script and all(_script(p.text) == script for _, p in top):
                for alternative in ranked[3:]:
                    if _script(alternative[1].text) not in (None, script):
                        top[-1] = alternative
                        break
        return top

    def candidate_ids(self, claim: Claim) -> list[str]:
        """Measure the configured retriever independently of the verifier."""
        ranked = self._rank(_passage(claim.text), tuple(self.passages), suggest=True,
                            semantic=self.ranker is not None)
        return [key for key, _ in ranked]

    def _judge(self, query: Passage, key: str, premise: Passage) -> Match:
        # Cosine similarity cannot establish support or override a hard check.
        decision = _check(query, premise, _overlap(query, premise), self.infer)
        if decision[0] == "supported":
            for other in self.passages[key]:
                if other is premise or other.terms != premise.terms:
                    continue
                alternative = _check(query, other, _overlap(query, other), None)
                if alternative[0] == "contradicted":
                    decision = alternative
                    break
        return Match(key, *decision)

    def match(self, claim: Claim, *, suggest: bool = False) -> list[Match]:
        query = _passage(claim.text)
        ids = tuple(self.passages) if suggest else claim.citations
        first = self._rank(query, ids, suggest=suggest, semantic=False)
        checked = {(key, p.text): self._judge(query, key, p) for key, p in first}
        matches = list(checked.values())
        if any(m.verdict == "contradicted" for m in matches):
            return matches
        anchors = dict(first)
        decided = suggest and any(m.verdict == "supported" for m in matches)
        if not suggest:
            # One supported citation must not hide a conflict in a second,
            # initially inconclusive citation. Do not revisit decided IDs.
            ids = tuple(m.evidence_id for m in matches if m.verdict == "insufficient")
        alternatives = len(ids) > 3 or any(len(self.passages.get(key, ())) > 1 for key in ids)
        if self.ranker and not decided and alternatives:
            second = self._rank(query, ids, suggest=suggest, semantic=True)
            anchors.update(second)
            updated = {key: checked.get((key, p.text)) or self._judge(query, key, p) for key, p in second}
            matches = list(updated.values()) if suggest else [updated.get(m.evidence_id, m) for m in matches]
        if self.windows and self.infer and not any(m.verdict == "contradicted" for m in matches):
            # No new IDs, no pooling across documents and at most one extra
            # inference per selected source. A hard contradiction always wins.
            matches = [
                contextual_match(query, anchors[m.evidence_id], m, self.windows[m.evidence_id], self.infer)
                if m.evidence_id in self.windows else m for m in matches
            ]
        return matches

    def verify(self, claims: list[Claim]) -> dict:
        failures = []
        context_matches = []
        context_supported = 0
        counts = {"supported": 0, "contradicted": 0, "insufficient": 0}
        for index, claim in enumerate(claims):
            matches = self.match(claim)
            conflict = next((item for item in matches if item.verdict == "contradicted"), None)
            support = next((item for item in matches if item.verdict == "supported"), None)
            if support and not conflict:
                counts["supported"] += 1
                if support.context_start is not None:
                    context_supported += 1
                    if len(context_matches) < 20:
                        context_matches.append({
                            "index": index, "line": claim.line, "evidence_id": support.evidence_id,
                            "passages": [support.context_start, support.context_start + 1],
                        })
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
                "context_enabled": self.use_context, "context_supported": context_supported,
                "context_matches": context_matches,
                "retrieval": "multilingual_e5" if self.ranker else "lexical",
                "mode": "local_nli" if self.infer else "rules"}
