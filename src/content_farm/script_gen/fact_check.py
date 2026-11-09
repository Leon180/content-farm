"""Narration number fact check — every non-trivial number must appear in research.

Narration is written in Chinese numerals for TTS (「五十九兆」), while research
mixes Chinese numerals, Arabic digits and English scale words. Both sides are
normalised to numeric values and compared with a small relative tolerance so
that rounding (59.8 兆 → 「大約六十兆」) still counts as sourced.

This catches the common failure: a plausible-looking number added while
writing that has no source behind it. It does not judge whether the research
itself is right.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_SMALL_UNITS = {"十": 10, "百": 100, "千": 1000}
_BIG_UNITS = {"萬": 10**4, "億": 10**8, "兆": 10**12}
_ENGLISH_SCALES = {"million": 10**6, "billion": 10**9, "trillion": 10**12}

_CN_CHARS = "".join(_DIGITS) + "".join(_SMALL_UNITS) + "".join(_BIG_UNITS) + "點"
_NUMBER_PATTERN = re.compile(
    rf"百分之(?P<pct>[{_CN_CHARS}]+)"
    rf"|(?P<cn>[{_CN_CHARS}]+)"
    r"|(?P<ar>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"\s*(?P<unit>[千百]?[萬億兆]|[千百]|million|billion|trillion)?",
    re.IGNORECASE,
)

# 千萬別、萬一、萬物、億萬 — idioms, not quantities.
_IDIOM_LEADING = frozenset("萬億兆點")
_QIANWAN_ADVERB_FOLLOWERS = frozenset("別不要記小")

# Integers up to this value are rhetorical (「一克」「兩座」「前五大」).
_RHETORICAL_MAX = 10
_CONTEXT_RADIUS = 15

# Narration rounds to one or two significant figures (2,095 億 → 「兩千億」).
DEFAULT_TOLERANCE = 0.05


@dataclass(frozen=True)
class NumberMention:
    text: str
    value: float
    context: str


def parse_chinese_number(token: str) -> float | None:
    """Parse a run of Chinese numeral characters; None if it is not a number."""
    if "點" in token:
        return _parse_decimal(token)
    if all(ch in _DIGITS for ch in token):
        # 「二零二零」 is read digit by digit; a single char is just its value.
        return float(int("".join(str(_DIGITS[ch]) for ch in token)))
    return _parse_positional(token)


def _parse_decimal(token: str) -> float | None:
    integer_part, _, fraction = token.partition("點")
    if not fraction or not all(ch in _DIGITS for ch in fraction):
        return None
    whole = parse_chinese_number(integer_part) if integer_part else 0.0
    if whole is None:
        return None
    return whole + float("0." + "".join(str(_DIGITS[ch]) for ch in fraction))


def _parse_positional(token: str) -> float | None:
    total, section, digit = 0, 0, 0
    for ch in token:
        if ch in _DIGITS:
            digit = _DIGITS[ch]
        elif ch in _SMALL_UNITS:
            section += (digit or 1) * _SMALL_UNITS[ch]
            digit = 0
        elif ch in _BIG_UNITS:
            total += (section + digit) * _BIG_UNITS[ch]
            section, digit = 0, 0
        else:
            return None
    return float(total + section + digit)


def _unit_multiplier(unit: str | None) -> float:
    if not unit:
        return 1.0
    lowered = unit.lower()
    if lowered in _ENGLISH_SCALES:
        return float(_ENGLISH_SCALES[lowered])
    multiplier = 1.0
    for ch in unit:
        multiplier *= _SMALL_UNITS.get(ch) or _BIG_UNITS[ch]
    return multiplier


def _is_idiom(token: str, text: str, end: int) -> bool:
    if token[0] in _IDIOM_LEADING:
        return True
    next_char = text[end:end + 1]
    return token == "千萬" and next_char in _QIANWAN_ADVERB_FOLLOWERS


def _context(text: str, start: int, end: int) -> str:
    left = max(0, start - _CONTEXT_RADIUS)
    return text[left:end + _CONTEXT_RADIUS].replace("\n", " ").strip()


def _mention_from_match(match: re.Match[str], text: str) -> NumberMention | None:
    start, end = match.span()
    if match.group("pct"):
        value = parse_chinese_number(match.group("pct"))
    elif match.group("cn"):
        token = match.group("cn")
        if _is_idiom(token, text, end):
            return None
        value = parse_chinese_number(token)
    else:
        digits = float(match.group("ar").replace(",", ""))
        value = digits * _unit_multiplier(match.group("unit"))
    if value is None:
        return None
    return NumberMention(
        text=match.group(0).strip(), value=value, context=_context(text, start, end),
    )


def extract_numbers(text: str) -> tuple[NumberMention, ...]:
    """Every number mentioned in ``text``, in order of appearance."""
    mentions = (_mention_from_match(m, text) for m in _NUMBER_PATTERN.finditer(text))
    return tuple(m for m in mentions if m is not None)


def _is_rhetorical(value: float) -> bool:
    return value.is_integer() and abs(value) <= _RHETORICAL_MAX


def _matches(value: float, sourced: Iterable[float], tolerance: float) -> bool:
    for candidate in sourced:
        scale = max(abs(value), abs(candidate))
        if scale == 0 or abs(value - candidate) / scale <= tolerance:
            return True
    return False


def find_unverified_numbers(
    narrations: Iterable[str],
    research_text: str,
    tolerance: float = DEFAULT_TOLERANCE,
) -> tuple[NumberMention, ...]:
    """Narration numbers with no research value within ``tolerance`` (relative)."""
    sourced = tuple(m.value for m in extract_numbers(research_text))
    return tuple(
        mention
        for narration in narrations
        for mention in extract_numbers(narration)
        if not _is_rhetorical(mention.value)
        and not _matches(mention.value, sourced, tolerance)
    )


def describe_mention(mention: NumberMention) -> str:
    """One-line label for youtube_meta.json's ``unverified_numbers``."""
    return f"{mention.text} ← 「{mention.context}」"
