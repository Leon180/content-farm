"""Harvest educational-hindsight comments from public YouTube videos.

Reuses the pipeline's existing YouTube OAuth credentials — the `youtube.force-ssl`
scope already granted for uploads also permits reading public comment threads, so
no additional API key is required.

Quota notes (default 10,000 units/day):
  search.list        = 100 units per call
  commentThreads.list=   1 unit per call
So the search step is the expensive one; keep `max_videos_per_query` modest.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Any, Iterator

from content_farm.curriculum_map.patterns import (
    RegretPolarity,
    classify_polarity,
    detect_subjects,
    is_candidate,
)

logger = logging.getLogger(__name__)

_YOUTUBE_API_SERVICE = "youtube"
_YOUTUBE_API_VERSION = "v3"
_MAX_COMMENT_PAGE_SIZE = 100


@dataclass(frozen=True)
class HarvestedComment:
    """One mined comment. Frozen — transforms return new copies."""

    comment_id: str
    video_id: str
    video_title: str
    text: str
    like_count: int
    published_at: str
    polarity: RegretPolarity
    subjects: tuple[str, ...] = field(default_factory=tuple)
    search_query: str = ""

    def to_record(self) -> dict[str, Any]:
        return {
            "comment_id": self.comment_id,
            "video_id": self.video_id,
            "video_title": self.video_title,
            "text": self.text,
            "like_count": self.like_count,
            "published_at": self.published_at,
            "polarity": self.polarity.value,
            "subjects": list(self.subjects),
            "search_query": self.search_query,
        }


@dataclass(frozen=True)
class HarvestConfig:
    """Search plan for one harvest run."""

    queries: tuple[str, ...]
    max_videos_per_query: int = 8
    max_comment_pages_per_video: int = 4
    region_code: str = "TW"
    relevance_language: str = "zh-Hant"

    def with_queries(self, queries: tuple[str, ...]) -> "HarvestConfig":
        return replace(self, queries=queries)


# Seed queries: videos whose comment sections already contain the hindsight we want.
DEFAULT_QUERIES: tuple[str, ...] = (
    "選錯科系",
    "後悔 科系",
    "學這個要幹嘛 數學",
    "數學 有什麼用",
    "選系 建議 高中生",
    "大學科系 出路",
    "早知道 學生時期",
    "高中生 生涯規劃",
)


def build_youtube_service(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    token_uri: str = "https://oauth2.googleapis.com/token",
) -> Any:
    """Build an authenticated YouTube Data API client from stored OAuth secrets."""
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    if not (client_id and client_secret and refresh_token):
        raise ValueError(
            "Missing YouTube OAuth credentials — set CF_YOUTUBE_CLIENT_ID, "
            "CF_YOUTUBE_CLIENT_SECRET and CF_YOUTUBE_REFRESH_TOKEN."
        )

    credentials = Credentials(
        token=None,
        refresh_token=refresh_token,
        client_id=client_id,
        client_secret=client_secret,
        token_uri=token_uri,
    )
    return build(
        _YOUTUBE_API_SERVICE,
        _YOUTUBE_API_VERSION,
        credentials=credentials,
        cache_discovery=False,
    )


def search_videos(service: Any, query: str, config: HarvestConfig) -> tuple[dict[str, str], ...]:
    """Return (video_id -> title) pairs for `query`. Errors degrade to empty."""
    try:
        response = (
            service.search()
            .list(
                q=query,
                part="snippet",
                type="video",
                maxResults=min(config.max_videos_per_query, 50),
                regionCode=config.region_code,
                relevanceLanguage=config.relevance_language,
            )
            .execute()
        )
    except Exception as exc:  # noqa: BLE001 — API failures must not abort the run
        logger.warning("search.list failed for %r: %s", query, exc)
        return ()

    return tuple(
        {"video_id": item["id"]["videoId"], "title": item["snippet"]["title"]}
        for item in response.get("items", [])
        if item.get("id", {}).get("videoId")
    )


def iter_comments(
    service: Any, video_id: str, max_pages: int
) -> Iterator[dict[str, Any]]:
    """Yield raw top-level comment snippets for `video_id`, paginating politely."""
    page_token: str | None = None
    for _ in range(max_pages):
        try:
            response = (
                service.commentThreads()
                .list(
                    videoId=video_id,
                    part="snippet",
                    maxResults=_MAX_COMMENT_PAGE_SIZE,
                    textFormat="plainText",
                    order="relevance",
                    pageToken=page_token,
                )
                .execute()
            )
        except Exception as exc:  # noqa: BLE001 — disabled comments are common
            logger.info("commentThreads.list stopped for %s: %s", video_id, exc)
            return

        for item in response.get("items", []):
            snippet = item.get("snippet", {}).get("topLevelComment", {}).get("snippet")
            if snippet:
                yield snippet

        page_token = response.get("nextPageToken")
        if not page_token:
            return


def harvest(service: Any, config: HarvestConfig) -> tuple[HarvestedComment, ...]:
    """Run the full search → comment → filter sweep. Returns deduplicated results."""
    collected: dict[str, HarvestedComment] = {}

    for query in config.queries:
        videos = search_videos(service, query, config)
        logger.info("query %r matched %d videos", query, len(videos))

        for video in videos:
            for snippet in iter_comments(
                service, video["video_id"], config.max_comment_pages_per_video
            ):
                text = (snippet.get("textDisplay") or "").strip()
                if not is_candidate(text):
                    continue

                polarity = classify_polarity(text)
                if polarity is None:
                    continue

                comment_id = snippet.get("id") or f"{video['video_id']}:{hash(text)}"
                if comment_id in collected:
                    continue

                collected[comment_id] = HarvestedComment(
                    comment_id=comment_id,
                    video_id=video["video_id"],
                    video_title=video["title"],
                    text=text,
                    like_count=int(snippet.get("likeCount") or 0),
                    published_at=snippet.get("publishedAt") or "",
                    polarity=polarity,
                    subjects=detect_subjects(text),
                    search_query=query,
                )

    return tuple(
        sorted(collected.values(), key=lambda c: c.like_count, reverse=True)
    )
