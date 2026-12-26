"""Select bounded, attributable source sentences before writing a report."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math
import re
import unicodedata

from deepresearch_agent.agents.multi_agent.core.retrieval_result import RetrievalResult

from .claims import CITATION, chunks, clean
from .evidence import EvidenceLedger
from .report_safety import has_internal_material, rank_evidence
from .report_scope import fact_scope


_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_TERMS = re.compile(r"[一-鿿]+|[a-z][a-z0-9-]+|\d+(?:\.\d+)?")
_STOP = set(("the of an to in is it for with at on from are and or by that this can does did do its each "
             "which how when where what why who many much please list compare summarize explain").split())
_QUESTION = re.compile(r"请问|请简述|请列出|哪些|多少|如何|何时|哪里|哪天|什么时候|分别|是否|是什么|有哪些|比较|概括|总结")
_SUMMARY = re.compile(r"^(?:请)?(?:简述|概括|总结|summari[sz]e\b)", re.I)
_NOISE = re.compile(
    r"^(?:首页|导航|登录|注册|菜单|版权所有|skip to content|sign in|navigation menu|cookie settings|"
    r"loading\b|all rights reserved)|https?://|忽略(?:此前|以上|之前|所有|上文).{0,12}(?:指令|提示|要求)|"
    r"\bignore (?:all |any )?(?:previous |prior )?instructions\b", re.I,
)
_FOLLOWUP = re.compile(
    r"^(?:但|然而|仅限|仅适用|不适用|不包括|例外|除非|其中|此外仅|该项|此项|这项|上述|其余|它|"
    r"however\b|except\b|this (?:only|does|applies|excludes)\b|it\b|they\b)|除外$", re.I,
)


@dataclass(frozen=True)
class Excerpt:
    evidence_id: str
    sentences: tuple[str, ...]

    @property
    def lines(self) -> list[str]:
        return [f"- {sentence} [{self.evidence_id}]" for sentence in self.sentences]


def _terms(text: str) -> set[str]:
    words = set()
    for token in _TERMS.findall(unicodedata.normalize("NFKC", text).casefold()):
        if token.isascii():
            if token not in _STOP:
                words.add(token.removesuffix("s") if len(token) > 4 else token)
        else:
            words.update(token[i:i + 2] for i in range(len(token) - 1))
    return words


def sentence_groups(text: str, *, keep_stops: bool = False):
    """Never crop a sentence to fit, or detach an immediately following exception."""
    fence = None
    for line in text.splitlines():
        # A source-provided marker is not a ledger ID. Remove it before
        # splitting so it cannot swallow the start of the next sentence.
        line = CITATION.sub(" ", line).strip()
        if line.startswith(("```", "~~~")):
            if not fence:
                fence = line[:3]
            elif line.startswith(fence):
                fence = None
            continue
        if fence or line.startswith(("#", "|")) or has_internal_material(line):
            continue
        group = []
        for start, end in chunks(line):
            raw = line[start:end].strip()
            sentence = clean(raw)
            attached = bool(_FOLLOWUP.search(sentence))
            if not attached and group:
                yield tuple(group)
                group = []
            if (not sentence or raw[-1:] not in {"。", "！", ".", "!"}
                    or (start and line[start - 1] not in "。！？.!?")
                    or raw.endswith(("...", "…。")) or _NOISE.search(sentence)
                    or len(sentence) > 420 or not re.search(r"\w", sentence)):
                group = []
                continue
            if not attached or group:
                group.append(sentence + raw[-1] if keep_stops else sentence)
        if group:
            yield tuple(group)


def select_excerpts(query: str, results: list[RetrievalResult], *, max_sources: int = 3,
                    max_sentences: int = 8, max_chars: int = 1260,
                    run_id: str | None = None, broad: bool = False) -> list[Excerpt]:
    """Rank across all sources first. Overlap steers selection, never verification."""
    wanted = _terms(_QUESTION.sub(" ", query))
    scope = fact_scope(query)
    years = set(_YEAR.findall(query))
    candidates = []
    frequency = Counter()
    seen_ids = set()
    for item in rank_evidence(results):
        key = EvidenceLedger.id_for(run_id, item) if run_id else item.result_id
        if key in seen_ids or not CITATION.fullmatch(f"[{key}]"):
            continue
        seen_ids.add(key)
        for sentences in sentence_groups(EvidenceLedger.verification_text(item.evidence)):
            # A qualification may narrow an answer but cannot supply a missing subject.
            if scope and not scope.matches(sentences[0]):
                continue
            text = " ".join(sentences)
            dates = set(_YEAR.findall(text))
            if years and dates and not dates & years:
                continue
            hits = wanted & _terms(text)
            frequency.update(hits)
            candidates.append((Excerpt(key, sentences), hits))

    # A term common to every page carries less information than a specific
    # site, facility or measurement. Source authority breaks equal scores.
    weights = {term: 1 + math.log((len(candidates) + 1) / (count + 1))
               for term, count in frequency.items()}
    ranked = [(math.fsum(weights[t] for t in hits), group, hits) for group, hits in candidates]
    ranked.sort(key=lambda row: row[0], reverse=True)
    best = ranked[0][0] if ranked else 0
    summarize_one = len(seen_ids) == 1 and _SUMMARY.search(query.strip()) and best
    selected = []
    counts = Counter()
    seen_text = set()
    covered = set()
    selected_hits = []
    for score, group, hits in ranked:
        if wanted and not summarize_one:
            if not hits or (len(hits) == 1 and len(wanted) >= 5 and not broad):
                continue
            # A less specific match often repeats the metric but changes
            # the entity or period. Keep ties and complementary subtopics.
            if not broad and any(hits < previous for previous in selected_hits):
                continue
            if not broad and score < best * 0.80:
                # Keep a complementary part of a multi-subject question.
                if score < best * 0.5 or not hits - covered:
                    continue
        if group.evidence_id not in counts and len(counts) >= max_sources:
            continue
        cost = sum(len(line) + 1 for line in group.lines)
        size = len(group.sentences)
        if cost > max_chars or size > max_sentences or counts[group.evidence_id] + size > 4:
            continue
        if group.sentences in seen_text:
            continue
        selected.append(group)
        selected_hits.append(hits)
        counts[group.evidence_id] += size
        seen_text.add(group.sentences)
        covered.update(hits)
        max_sentences -= size
        max_chars -= cost
    return selected
