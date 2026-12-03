"""Quick harness: call generate_chapter_outline_only and pretty-print the result.

Usage:
    python scripts/try_chapter_outline.py --topic "..." --genre knowledge
    python scripts/try_chapter_outline.py --topic "..." --genre listicle_ranking --length medium
"""

from __future__ import annotations

import argparse
import asyncio
import json

from content_farm.config import Settings
from content_farm.llm.cache import FileCache
from content_farm.llm.client import LLMClient
from content_farm.script_gen.generator import ScriptGenerator
from content_farm.script_gen.schemas import ScriptRequest
from content_farm.types import GenreTemplate, Orientation, Tone, VideoLength


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--topic", required=True)
    parser.add_argument("--keywords", nargs="*", default=[])
    parser.add_argument(
        "--length",
        choices=[v.value for v in VideoLength if v is not VideoLength.SHORT],
        default="long",
    )
    parser.add_argument(
        "--genre",
        choices=[g.value for g in GenreTemplate],
        default="knowledge",
    )
    parser.add_argument(
        "--tone",
        choices=[t.value for t in Tone],
        default="educational",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    settings = Settings()  # type: ignore[call-arg]
    llm = LLMClient(api_key=settings.anthropic_api_key.get_secret_value())
    cache = FileCache(settings.cache_dir)
    gen = ScriptGenerator(llm=llm, cache=cache, settings=settings)

    request = ScriptRequest(
        topic=args.topic,
        keywords=tuple(args.keywords),
        video_length=VideoLength(args.length),
        tone=Tone(args.tone),
        orientation=Orientation.LANDSCAPE,
        genre=GenreTemplate(args.genre),
    )

    try:
        outline = await gen.generate_chapter_outline_only(request)
    finally:
        await llm.close()

    print(json.dumps(outline.model_dump(), indent=2, ensure_ascii=False))
    print()
    print("=" * 60)
    print(f"Title: {outline.video_title}")
    print(f"Chapters: {len(outline.chapters)}")
    total = sum(c.duration_seconds for c in outline.chapters)
    print(f"Total duration: {total:.0f}s ({total / 60:.1f} min)")
    print()
    for ch in outline.chapters:
        m = int(ch.start_timestamp // 60)
        s = int(ch.start_timestamp % 60)
        print(f"  {m:02d}:{s:02d}  ch{ch.chapter_number} — {ch.title} ({ch.duration_seconds:.0f}s)")
        print(f"         hook: {ch.hook}")
        print(f"         payoff: {ch.payoff}")


if __name__ == "__main__":
    asyncio.run(main())
