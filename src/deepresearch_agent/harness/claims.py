"""Common Markdown boundaries for citation placement and verification."""
from __future__ import annotations

import re
from dataclasses import dataclass

CITATION = re.compile(r"\[\^?(ev_[A-Za-z0-9_-]+)\]")
# A citation after punctuation belongs to the sentence on its left. Decimal
# points, links and the full stop in a numbered list are not boundaries.
_END = re.compile(
    r"(?:[。！？!?；;]+|\.(?=\s|$))"
    r"(?:[ \t]*\[\^?ev_[A-Za-z0-9_-]+\])*"
)
_PREFIX = re.compile(r"^\s*(?:>\s*)?(?:(?:[-*+]|\d+[.)、])\s+)?")
_EXCLUDED = re.compile(r"^(?:局限(?:性)?|限制|方法|研究方法|证据引用|参考(?:来源|资料|文献)|references?|limitations?|methods?)\s*$", re.I)
_LINK = re.compile(r"!?\[([^\]]+)\]\([^)]+\)")
_TABLE_RULE = re.compile(r"^\s*\|?[\s:|-]+\|[\s:|-]*$")
# Keep a short, non-factual preface with its following clause. Split two
# measurements joined by a comma so a second value cannot hide behind the first.
_MEASURES = re.compile(
    r"(?:，|,(?!\d{3}(?:\D|$))|并且|而且|但|且|而|\s+(?:and|while|but)\s+(?=[a-z]))"
    r"(?=[^，,。；;!?]*\d)", re.I,
)
_DATE_PREFIX = re.compile(r"(?:截至|在|于)?\s*\d{4}\s*年?(?:\s*\d{1,2}\s*月)?(?:\s*\d{1,2}\s*日)?")
# An introductory batch or stage label is part of the fact it scopes.
# Only allow a bare label before the comma, never a second measurement.
_ORDINAL_PREFIX = re.compile(
    r"(?:在|于)?第\s*\d+\s*(?:阶段|轮|批|组|季度|期|周)(?:测试|比赛|试验|调查)?(?:中|时|期间)?|"
    r"(?:in|during|for) (?:phase|stage|group|round|batch|week|quarter) \d+"
    r"(?: of (?:the )?(?:[a-z'-]+ ){0,4}(?:trial|study|survey|experiment|test|competition|season))?",
    re.I,
)


@dataclass(frozen=True)
class Claim:
    text: str
    citations: tuple[str, ...]
    line: int
    end: int  # insertion offset inside the original line


def clean(text: str) -> str:
    text = _LINK.sub(r"\1", CITATION.sub("", text))
    return re.sub(r"\s+", " ", re.sub(r"[*_|`]", " ", text)).strip(" ，,。；;.!！？?")


def chunks(text: str):
    """Yield (start, end) offsets for sentences and independent measurements."""
    start = 0
    # IDs contain digits. Mask them without moving offsets in the original line.
    masked = CITATION.sub(lambda m: "\0" * len(m[0]), text)
    for end in [match.end() for match in _END.finditer(text)] + [len(text)]:
        for part in _MEASURES.finditer(masked, start, end):
            left = masked[start:part.start()].strip()
            if part[0] in {",", "，"} and _ORDINAL_PREFIX.fullmatch(left):
                continue
            if re.search(r"\d", left) and not _DATE_PREFIX.fullmatch(left):
                yield start, part.start()
                start = part.end()
        if end > start:
            yield start, end
        start = end


def extract_claims(report: str) -> list[Claim]:
    claims = []
    excluded = False
    fence = None
    lines = report.splitlines()
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if line.startswith(("```", "~~~")):
            if fence is None:
                fence = line[:3]
            elif line.startswith(fence):
                fence = None
            continue
        if fence or not line:
            continue
        if line.startswith("#"):
            excluded = bool(_EXCLUDED.fullmatch(line.lstrip("# ").strip()))
            continue
        if excluded or _TABLE_RULE.fullmatch(raw) or (line.startswith(("[^ev_", "[ev_")) and "]:" in line):
            continue
        if "|" in line and number < len(lines) and _TABLE_RULE.fullmatch(lines[number]):
            continue
        offset = _PREFIX.match(raw).end()
        body = raw[offset:].rstrip().rstrip("|").rstrip()
        for start, end in chunks(body):
            fragment = body[start:end].rstrip()
            ids = tuple(dict.fromkeys(CITATION.findall(fragment)))
            text = clean(fragment)
            if not text or not re.search(r"[\w]", text):
                continue
            if not ids and not re.search(r"\d", text) and text.endswith((":", "：")):
                continue
            claims.append(Claim(text, ids, number, offset + start + len(fragment)))
    return claims
