"""Bounded adjacent evidence for the optional local entailment check."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .grounding import Inference, Match, Passage


# Keep demonstratives and explicit references separate from topic similarity.
_REFERENCE = re.compile(
    r"^(?:它|其|这里|其中|该|此|这|同年|同月|当年|当月|当日|当天|现场|随后|届时)"
    r"|在那里|在这里|该区域|该期间|期间"
    r"|\b(?:it|its|they|their|them|there|this|these|that|those|she|he|her|his)\b", re.I,
)
_AMBIGUOUS = re.compile(r"前者|后者|分别|各自|\b(?:former|latter|respectively)\b", re.I)
_UNIVERSAL = re.compile(r"全年|整年|全市|所有|一律|无一例外|\b(?:every|all|always|throughout|everyone)\b", re.I)
_RESTRICTION = re.compile(r"不得|禁止|仅限|除外|不允许|只限|\b(?:except|excludes?|prohibited|forbidden|only)\b", re.I)
_MONTHS = "january february march april may june july august september october november december".split()
_DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_PERIODS = [(en, zh) for en, zh in zip(_MONTHS, "一 二 三 四 五 六 七 八 九 十 十一 十二".split())]
_PERIODS += list(zip(_DAYS, "一二三四五六日"))


def _periods(text: str) -> set[str]:
    result = set()
    for name, number in _PERIODS:
        # Exclude the modal verb "may" and the suffix of 十一月 / 十二月.
        english = r"\bMay\b" if name == "may" else rf"(?i)\b{name}s?\b"
        chinese = rf"(?<!十){number}月" if name in _MONTHS else rf"(?:周|星期){number}"
        if re.search(english, text) or re.search(chinese, text):
            result.add(name)
    return result


@dataclass(frozen=True)
class Window:
    start: int
    left: Passage
    right: Passage
    text: str

    def relevance(self, query: Passage) -> int:
        left = query.terms & (self.left.terms - self.right.terms)
        right = query.terms & (self.right.terms - self.left.terms)
        if not (left and right) and not _REFERENCE.search(self.right.text):
            return 0
        return 1 + len(left) + len(right)

    def eligible(self, query: Passage) -> bool:
        if len(self.text) > 900 or _AMBIGUOUS.search(self.text):
            return False
        if _UNIVERSAL.search(query.text) and not _UNIVERSAL.search(self.text):
            return False
        if not _periods(query.text).issubset(_periods(self.text)):
            return False
        # A quantity must already be bound to one statement. Never gather
        # different numbers or units from the two sentences to make a match.
        if query.values:
            if not query.values <= self.right.values:
                return False
            if self.left.values and not _REFERENCE.search(self.right.text):
                return False
        if query.direction and self.right.direction != query.direction:
            return False
        if self.left.direction * self.right.direction < 0:
            return False
        return True


def contextual_match(query: Passage, anchor: Passage, match: Match, windows: list[Window],
                     infer: Inference) -> Match:
    if match.reason not in {"nli_uncertain", "missing_value_or_unit", "missing_period", "nli_entailment"}:
        return match
    candidates = [w for w in windows if w.left is anchor or w.right is anchor]
    best = max(candidates, key=lambda w: w.relevance(query), default=None)
    if not best:
        return match
    # A tentative single-sentence inference cannot ignore an adjacent
    # restriction or assert a missing day or month.
    if match.verdict == "supported":
        neighbor = best.right if best.left is anchor else best.left
        missing_period = _periods(query.text) - _periods(anchor.text)
        if not missing_period and not (_RESTRICTION.search(neighbor.text) and match.score < 0.8):
            return match
        match = replace(match, verdict="insufficient", reason="unresolved_scope")
    if not best.relevance(query) or not best.eligible(query):
        return match
    # A two-sentence premise could omit an immediate exception on either
    # side. Withhold the promotion instead of silently cutting it off.
    for adjacent in windows:
        if adjacent.left is best.right and _RESTRICTION.search(adjacent.right.text):
            return match
        if adjacent.right is best.left and _RESTRICTION.search(adjacent.left.text):
            return match
    label, confidence = infer(best.text, query.text)
    if label == "entailment" and confidence >= 0.8:
        return replace(match, verdict="supported", reason="nli_context", score=confidence,
                       context_start=best.start, context_outcome="supported")
    # Preserve the original single-passage decision and its score. The
    # evaluator analyzes the additional inference separately for each source.
    return replace(match, context_outcome="below_threshold" if label == "entailment" else label)
