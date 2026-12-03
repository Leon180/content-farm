"""Harvest educational-hindsight posts and pushes from PTT.

PTT is the cleanest Taiwanese corpus for this task: publicly readable without an
account, stable HTML, and its own search endpoint — so we query directly for the
hindsight phrases instead of crawling whole boards.

Politeness: single-threaded with a fixed delay between requests. Keep it that way.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterator
from urllib.parse import quote

import requests
from lxml import html as lxml_html

from content_farm.curriculum_map.patterns import (
    RegretPolarity,
    classify_polarity,
    detect_subjects,
    is_candidate,
)

logger = logging.getLogger(__name__)

_PTT_BASE = "https://www.ptt.cc"
_OVER_18_COOKIES = {"over18": "1"}
_USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) content-farm-research/1.0"
_REQUEST_DELAY_SECONDS = 1.0
_REQUEST_TIMEOUT_SECONDS = 20

# Boards where people look back on their education. Career boards carry the
# strongest hindsight; student boards carry the live confusion.
DEFAULT_BOARDS: tuple[str, ...] = (
    "Tech_Job",
    "Salary",
    "Soft_Job",
    "SENIORHIGH",
    "studyabroad",
    "Gossiping",
)

DEFAULT_SEARCH_TERMS: tuple[str, ...] = (
    "早知道",
    "後悔 科系",
    "選錯",
    "數學 用不到",
    "學這個",
    "重來一次",
)


@dataclass(frozen=True)
class PttItem:
    """One mined PTT post body or push. Frozen — transforms return new copies."""

    board: str
    article_url: str
    article_title: str
    author: str
    text: str
    kind: str  # "post" | "push"
    polarity: RegretPolarity
    subjects: tuple[str, ...] = field(default_factory=tuple)
    search_term: str = ""

    def to_record(self) -> dict[str, Any]:
        return {
            "board": self.board,
            "article_url": self.article_url,
            "article_title": self.article_title,
            "author": self.author,
            "text": self.text,
            "kind": self.kind,
            "polarity": self.polarity.value,
            "subjects": list(self.subjects),
            "search_term": self.search_term,
        }


def _make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": _USER_AGENT})
    session.cookies.update(_OVER_18_COOKIES)
    return session


def _get(session: requests.Session, url: str) -> str | None:
    """Fetch `url`, returning None on any failure. Always sleeps to stay polite."""
    time.sleep(_REQUEST_DELAY_SECONDS)
    try:
        response = session.get(url, timeout=_REQUEST_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        logger.warning("PTT request failed %s: %s", url, exc)
        return None
    if response.status_code != 200:
        logger.info("PTT %s returned %s", url, response.status_code)
        return None
    return response.text


def search_articles(
    session: requests.Session, board: str, term: str, max_pages: int = 2
) -> tuple[dict[str, str], ...]:
    """Return article links for `term` on `board` via PTT's own search endpoint."""
    found: dict[str, str] = {}
    for page in range(1, max_pages + 1):
        url = f"{_PTT_BASE}/bbs/{board}/search?page={page}&q={quote(term)}"
        page_html = _get(session, url)
        if not page_html:
            break

        tree = lxml_html.fromstring(page_html)
        anchors = tree.xpath('//div[contains(@class,"r-ent")]//div[@class="title"]/a')
        if not anchors:
            anchors = tree.xpath('//div[@class="title"]/a')
        if not anchors:
            break

        for anchor in anchors:
            href = anchor.get("href") or ""
            title = (anchor.text_content() or "").strip()
            if href:
                found[_PTT_BASE + href] = title

    return tuple({"url": url, "title": title} for url, title in found.items())


def _extract_author(tree: Any) -> str:
    values = tree.xpath('//div[@class="article-metaline"]/span[@class="article-meta-value"]/text()')
    return (values[0].strip() if values else "").split()[0] if values else ""


def _split_body_and_pushes(page_html: str) -> tuple[str, tuple[str, ...]]:
    """Return (main post body, push texts) from an article page."""
    tree = lxml_html.fromstring(page_html)

    pushes = tuple(
        text.strip().lstrip(":").strip()
        for text in tree.xpath('//div[@class="push"]/span[contains(@class,"push-content")]/text()')
        if text and text.strip().lstrip(":").strip()
    )

    main_nodes = tree.xpath('//div[@id="main-content"]')
    if not main_nodes:
        return "", pushes

    raw = main_nodes[0].text_content()
    # Everything before the first push block is the post body.
    body = re.split(r"\n※ 發信站", raw, maxsplit=1)[0]
    body = re.sub(r"^.*?時間.*?\n", "", body, count=1, flags=re.DOTALL)
    return body.strip(), pushes


def iter_article_items(
    session: requests.Session, board: str, article: dict[str, str], term: str
) -> Iterator[PttItem]:
    """Yield every hindsight-matching body paragraph and push from one article."""
    page_html = _get(session, article["url"])
    if not page_html:
        return

    tree = lxml_html.fromstring(page_html)
    author = _extract_author(tree)
    body, pushes = _split_body_and_pushes(page_html)

    for paragraph in (p.strip() for p in body.split("\n") if p.strip()):
        if not is_candidate(paragraph):
            continue
        polarity = classify_polarity(paragraph)
        if polarity is None:
            continue
        yield PttItem(
            board=board,
            article_url=article["url"],
            article_title=article["title"],
            author=author,
            text=paragraph,
            kind="post",
            polarity=polarity,
            subjects=detect_subjects(paragraph),
            search_term=term,
        )

    for push in pushes:
        if not is_candidate(push, min_length=6):
            continue
        polarity = classify_polarity(push)
        if polarity is None:
            continue
        yield PttItem(
            board=board,
            article_url=article["url"],
            article_title=article["title"],
            author="",
            text=push,
            kind="push",
            polarity=polarity,
            subjects=detect_subjects(push),
            search_term=term,
        )


def harvest(
    boards: tuple[str, ...] = DEFAULT_BOARDS,
    terms: tuple[str, ...] = DEFAULT_SEARCH_TERMS,
    max_pages_per_term: int = 2,
    max_articles_per_term: int = 12,
) -> tuple[PttItem, ...]:
    """Run the full board × term sweep. Deduplicates by (url, text)."""
    session = _make_session()
    collected: dict[tuple[str, str], PttItem] = {}

    for board in boards:
        for term in terms:
            articles = search_articles(session, board, term, max_pages_per_term)
            logger.info("PTT %s / %r -> %d articles", board, term, len(articles))

            for article in articles[:max_articles_per_term]:
                for item in iter_article_items(session, board, article, term):
                    collected.setdefault((item.article_url, item.text), item)

    return tuple(collected.values())
