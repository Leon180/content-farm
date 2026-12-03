#!/usr/bin/env python3
"""Track B — build the 後悔語料庫 from YouTube comments and PTT.

Usage:
    python scripts/harvest_regret_corpus.py --out data/curriculum_map/regret_corpus
    python scripts/harvest_regret_corpus.py --source ptt --out <dir>
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from content_farm.curriculum_map import ptt_source, youtube_source  # noqa: E402

logger = logging.getLogger("harvest")


def load_dotenv(path: Path) -> dict[str, str]:
    """Minimal .env reader — avoids adding a dependency just for this script."""
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, raw = stripped.partition("=")
        values[key.strip()] = raw.strip().strip('"').strip("'")
    return values


def write_jsonl(records: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    logger.info("wrote %d records -> %s", len(records), path)


def summarize(records: list[dict[str, Any]], label: str) -> None:
    if not records:
        print(f"\n[{label}] no records")
        return
    polarity = Counter(r["polarity"] for r in records)
    subjects = Counter(s for r in records for s in r.get("subjects", []))
    print(f"\n[{label}] {len(records)} records")
    print("  polarity:", dict(polarity))
    print("  subjects:", dict(subjects.most_common(12)))


def run_youtube(env: dict[str, str], out_dir: Path) -> list[dict[str, Any]]:
    try:
        service = youtube_source.build_youtube_service(
            client_id=env.get("CF_YOUTUBE_CLIENT_ID", ""),
            client_secret=env.get("CF_YOUTUBE_CLIENT_SECRET", ""),
            refresh_token=env.get("CF_YOUTUBE_REFRESH_TOKEN", ""),
        )
    except Exception as exc:  # noqa: BLE001 — credential problems must not be silent
        logger.error("YouTube auth failed: %s", exc)
        return []

    config = youtube_source.HarvestConfig(
        queries=youtube_source.DEFAULT_QUERIES,
        max_videos_per_query=8,
        max_comment_pages_per_video=3,
    )
    comments = youtube_source.harvest(service, config)
    records = [c.to_record() for c in comments]
    write_jsonl(records, out_dir / "youtube.jsonl")
    return records


def run_ptt(out_dir: Path) -> list[dict[str, Any]]:
    items = ptt_source.harvest(
        boards=("Tech_Job", "Salary", "Soft_Job", "SENIORHIGH"),
        terms=("早知道", "後悔 科系", "選錯", "數學"),
        max_pages_per_term=1,
        max_articles_per_term=8,
    )
    records = [item.to_record() for item in items]
    write_jsonl(records, out_dir / "ptt.jsonl")
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="Harvest the regret corpus")
    parser.add_argument("--source", choices=("all", "youtube", "ptt"), default="all")
    parser.add_argument("--out", default="data/curriculum_map/regret_corpus")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    env = {**load_dotenv(PROJECT_ROOT / ".env"), **os.environ}
    out_dir = PROJECT_ROOT / args.out

    all_records: list[dict[str, Any]] = []
    if args.source in ("all", "youtube"):
        records = run_youtube(env, out_dir)
        summarize(records, "youtube")
        all_records.extend(records)
    if args.source in ("all", "ptt"):
        records = run_ptt(out_dir)
        summarize(records, "ptt")
        all_records.extend(records)

    summarize(all_records, "combined")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
