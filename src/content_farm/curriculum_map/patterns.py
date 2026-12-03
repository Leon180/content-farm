"""Regret / utility-gap language patterns for mining the 後悔語料庫.

These patterns identify user-generated statements about educational hindsight —
the raw material for utility-value framing. Per Canning & Harackiewicz (2015),
self-generated utility value outperforms directly-communicated utility value,
so real people's own words are the highest-value script material we can source.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Final


class RegretPolarity(str, Enum):
    """Which direction the hindsight points."""

    REGRET = "regret"      # 早知道就…／後悔
    GRATITUDE = "gratitude"  # 幸好當初…
    CONFUSION = "confusion"  # 學這個到底要幹嘛


# Ordered most-specific first so the first match wins during classification.
_REGRET_SOURCES: Final[tuple[str, ...]] = (
    r"早(一?點)?知道",
    r"要是早",
    r"如果早",
    r"後悔",
    r"當初(如果|要是|沒|不該|應該)",
    r"希望(有人|當初有人)",
    r"沒(有)?人(跟我說|告訴我|提醒我)",
    r"(現在|出社會|畢業後)才(知道|懂|發現|明白)",
    r"讀(了|完)才(知道|發現)",
    r"白(讀|學|念|花)",
    r"浪費(了)?(我)?(好幾年|四年|三年|兩年|時間|青春)",
    r"重(來|新)(一次|選)",
    r"再選一次",
    r"選錯(系|科|組|路)",
    r"填錯",
    r"走錯路",
)

_GRATITUDE_SOURCES: Final[tuple[str, ...]] = (
    r"(幸好|還好|慶幸)(我|當初|那時)",
    r"最(慶幸|感謝)",
    r"還好(有|沒)",
    r"多虧",
)

_CONFUSION_SOURCES: Final[tuple[str, ...]] = (
    r"學(這個|這些|它)?(到底)?(要|是)?(幹嘛|幹麻|幹什麼|做什麼|有什麼用)",
    r"(以後|出社會|長大)(根本)?(用不到|用不著|不會用)",
    r"考完就(忘|還給老師)",
    r"到底(要|能)(用在|幹)",
    r"有什麼用",
    r"為什麼(要|得)(學|念|讀)",
)

# Subject/field mentions — lets us attribute a regret to a curriculum node.
_SUBJECT_SOURCES: Final[dict[str, tuple[str, ...]]] = {
    "數學": (r"數學", r"微積分", r"三角函數", r"對數", r"矩陣", r"機率", r"統計", r"線性代數"),
    "物理": (r"物理", r"力學", r"電磁", r"波動", r"熱力"),
    "化學": (r"化學", r"有機化學", r"莫耳", r"氧化還原"),
    "生物": (r"生物", r"遺傳", r"細胞", r"生態"),
    "英文": (r"英文", r"英語", r"多益", r"托福"),
    "國文": (r"國文", r"文言文", r"古文", r"作文"),
    "程式": (r"程式", r"寫程式", r"coding", r"演算法", r"資料結構", r"python"),
    "地科": (r"地科", r"地球科學", r"天文", r"地質"),
    "歷史": (r"歷史", r"史地"),
    "地理": (r"地理",),
    "公民": (r"公民", r"法律常識", r"經濟學"),
    "理財": (r"理財", r"投資", r"複利", r"報稅", r"勞健保", r"財商"),
}


def _compile(sources: tuple[str, ...]) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(s, re.IGNORECASE) for s in sources)


REGRET_PATTERNS: Final = _compile(_REGRET_SOURCES)
GRATITUDE_PATTERNS: Final = _compile(_GRATITUDE_SOURCES)
CONFUSION_PATTERNS: Final = _compile(_CONFUSION_SOURCES)
SUBJECT_PATTERNS: Final[dict[str, tuple[re.Pattern[str], ...]]] = {
    subject: _compile(sources) for subject, sources in _SUBJECT_SOURCES.items()
}

_POLARITY_ORDER: Final = (
    (RegretPolarity.REGRET, REGRET_PATTERNS),
    (RegretPolarity.GRATITUDE, GRATITUDE_PATTERNS),
    (RegretPolarity.CONFUSION, CONFUSION_PATTERNS),
)


def classify_polarity(text: str) -> RegretPolarity | None:
    """Return the hindsight polarity of `text`, or None when it matches nothing."""
    for polarity, patterns in _POLARITY_ORDER:
        if any(pattern.search(text) for pattern in patterns):
            return polarity
    return None


def detect_subjects(text: str) -> tuple[str, ...]:
    """Return every curriculum subject mentioned in `text`, sorted for stability."""
    hits = tuple(
        subject
        for subject, patterns in SUBJECT_PATTERNS.items()
        if any(pattern.search(text) for pattern in patterns)
    )
    return tuple(sorted(hits))


def is_candidate(text: str, *, min_length: int = 8, max_length: int = 600) -> bool:
    """Cheap pre-filter before the more expensive classification work."""
    if not (min_length <= len(text) <= max_length):
        return False
    return classify_polarity(text) is not None
