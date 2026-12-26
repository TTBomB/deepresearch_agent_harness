"""Conservative scope check for short, single-fact extractive questions."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import re
import unicodedata


# Leave summaries, comparisons and multi-part questions to the ordinary ranker.
_MULTI = re.compile(
    r"总结|概括|简述|列出|比较|对比|分别|哪些|如何|谁|是否|能否|为什么|吗|或者|、|"
    r"(?<=[一-鿿]{2})[和与及](?=[一-鿿]{2})|"
    r"\b(?:and|or|each|compare|explain|summari[sz]e|list|why|who)\b"
)
_ASK = re.compile(
    r"(?P<clock>几点(?:钟)?|\bwhat time\b)"
    r"|(?P<weekday>周几|\b(?:which|what) day of the week\b)"
    r"|(?P<time>哪天|何时|什么时候|\b(?:when|(?:which|what) (?:date|day))\b)"
    r"|(?P<place>哪里|哪儿|何处|\bwhere\b)"
    r"|(?P<amount>多少|几(?=[个条名辆件种次天小时分钟人座本台])|多长|多久|"
    r"\bhow (?:many|much|long|far|often)\b)"
)
_ENGLISH_METRIC = re.compile(r"^what (?:is|was)\b.*\b(?:price|cost|number|rate|duration|time|length|weight)\b")
_UNIT = re.compile(r"^(?:公里|千米|厘米|毫米|平方米|米|千克|公斤|克|吨|毫秒|秒|分钟|小时|天|年|万元|元|摄氏度)")
_UNRESOLVED = re.compile(
    r"尚未|暂未|待定|另行通知|有待确认|未(?:公布|公开|确定|披露|提供|说明)|"
    r"\b(?:tbd|tba|unknown|to be (?:announced|confirmed|determined)|"
    r"not (?:yet )?(?:available|announced|disclosed|published|confirmed))\b"
)
_CLOCK = re.compile(
    r"(?:\d+|[一二三四五六七八九十零〇两]+)(?:点|时)|\d{1,2}:\d{2}|\d+\s*[ap]\.?m\b|\b(?:noon|midnight)\b"
)
_WEEKDAY = re.compile(r"周[一二三四五六日天1-7]|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b")
_DATE = re.compile(
    r"(?:\d+|[一二三四五六七八九十零〇]+)(?:月|日|号|年)|\b(?:19|20)\d\d\b|"
    r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b"
)
_TEMPORAL = {"clock": (_CLOCK,), "weekday": (_WEEKDAY,), "time": (_CLOCK, _WEEKDAY, _DATE)}
_PLACE = re.compile(
    r"位于|坐落|设在|设于|地点|地址|(?<!正)在|[一二三四五六七八九十\d](?:楼|层|号)|"
    r"\b(?:at|in|on|by|near|beside|opposite|outside|inside|behind|next to)\b"
)
_DESTINATION = re.compile(r"(?:开往|驶往|前往|发往|通往|飞往|抵达|至|到)[一-鿿]{1,2}")
_LABEL = re.compile(r"(?:第|周|\b(?:phase|stage|group|round|batch|week|quarter)\s+)$")
_NUMBER = re.compile(
    r"\d+(?:[.,]\d+)*|[零〇一二三四五六七八九十百千万亿两]+(?=[个条名辆件种次天小时分钟人座本台吨米千克元万亿岁公厘毫摄]|$)|"
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|"
    r"forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million)\b"
)
_TOKEN = re.compile(r"[一-鿿]+|[a-z][a-z0-9-]*|\d+(?:\.\d+)?")
_FUNCTION = re.compile(
    r"请问|请告诉我|请提供|根据|(?:公告|时刻表|报告|统计表)中|规定|需要|[的在了于为是有对按从]|"
    r"(?=周[一二三四五六日天])|(?<=季)"
)
_STOP = frozenset((
    "a an the in on from at for of to into by with under during as per is was are were "
    "have has had did does do can could will would please tell me what"
).split())


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("星期", "周").replace("礼拜", "周")
    return re.sub(r"(同比|环比)(?:变化|变动)", r"\1", text)


def _fragments(text: str) -> Iterator[tuple[str, ...]]:
    """One fragment per English word, identifier or uninterrupted Chinese span."""
    for match in _TOKEN.finditer(_FUNCTION.sub(" ", text)):
        token = match[0]
        if token.isascii():
            if token not in _STOP or re.match(r"[一-鿿]", match.string[match.end():]):
                if token.isalpha() and len(token) > 4:
                    token = token.removesuffix("s").removesuffix("ed")
                if token.isalpha() and len(token) > 3:
                    token = token.removesuffix("e")
                yield (token,)
        elif len(token) > 1:
            yield tuple(token[i:i + 2] for i in range(len(token) - 1))


def _requirements(subject: str) -> Iterator[tuple[str, ...]]:
    # A changed word boundary may remove one bigram. Require each character
    # to remain in a matched bigram, including both ends of each span.
    for parts in _fragments(subject):
        yield (parts[0],)
        if len(parts) > 1:
            yield from zip(parts, parts[1:])
            yield (parts[-1],)


@dataclass(frozen=True)
class FactScope:
    kind: str
    requirements: tuple[tuple[str, ...], ...]
    unit: str
    given: frozenset[str]
    destinations: tuple[str, ...]

    def matches(self, sentence: str) -> bool:
        """Require scope and an answer in one statement, before weighing relevance."""
        text = _normalize(sentence)
        if _UNRESOLVED.search(text) or any(part not in text for part in self.destinations):
            return False
        terms = {term for fragment in _fragments(text) for term in fragment}
        if any(terms.isdisjoint(options) for options in self.requirements):
            return False
        if self.kind == "amount":
            for value in _NUMBER.finditer(text):
                suffix = text[value.end():].lstrip()
                if self.unit:
                    if suffix.startswith(self.unit):
                        return True
                    continue
                # Calendar references, room numbers and clock times are not counts.
                if _LABEL.search(text[:value.start()]) or re.match(r"(?:年|月|日|号|点|时(?!间)|:\d)", suffix):
                    continue
                if value[0] not in self.given:
                    return True
            return False
        if self.kind in _TEMPORAL:
            return any(match[0] not in self.given for pattern in _TEMPORAL[self.kind]
                       for match in pattern.finditer(text))
        return self.kind == "place" and bool(_PLACE.search(text))


def fact_scope(query: str) -> FactScope | None:
    if not query or len(query) > 160:
        return None
    text = _normalize(query).strip()
    if _MULTI.search(text):
        return None
    questions = list(_ASK.finditer(text))
    unit = ""
    if len(questions) == 1:
        marker = questions[0]
        kind = marker.lastgroup
        assert kind is not None
        after = text[marker.end():].lstrip()
        if kind == "amount" and (match := _UNIT.match(after)):
            unit = match[0]
        subject = text[:marker.start()] + " " + after.removeprefix(unit)
    elif not questions and _ENGLISH_METRIC.search(text):
        kind, subject = "amount", text
    else:
        return None
    if kind in _TEMPORAL:
        subject = re.sub(r"日期|时间", " ", subject)
    requirements = tuple(_requirements(subject))
    if not requirements:
        return None
    # The same two station names in reverse order do not describe the same trip.
    destinations = _DESTINATION.findall(subject)
    if re.search(r"\bfrom\b.+\bto\b", subject):
        destinations.extend(re.findall(r"\bto\s+[a-z][\w-]*\b", subject))
    given = _NUMBER.findall(text)
    for pattern in _TEMPORAL.get(kind, ()):
        given.extend(pattern.findall(text))
    return FactScope(kind, requirements, unit, frozenset(given), tuple(destinations))
