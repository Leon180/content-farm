"""Generate images from a NovelAI job file, with the guards in content_farm.visual_gen.novelai.

Usage:
  .venv/bin/python scripts/nai_generate.py <job.json> [--max-images=N] [--dry-run] [--allow-anlas]
  .venv/bin/python scripts/nai_generate.py --account

Images go next to the job file (in <job_dir>/<job name>/); the ledger and lock live in .cache/novelai/. Re-running the
same job is a no-op (deduped by the ledger); change the prompt or seeds for new takes.
The token comes from NOVELAI_TOKEN or .secrets/novelai.env and is never printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from content_farm.visual_gen import novelai as nai

ROOT = Path(__file__).resolve().parent.parent
TOKEN_FILE = ROOT / ".secrets" / "novelai.env"
STATE_DIR = ROOT / ".cache" / "novelai"  # one ledger and lock for every job: caps and dedupe are global


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("job", nargs="?", type=Path)
    parser.add_argument("--max-images", type=int, default=4)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-anlas", action="store_true")
    parser.add_argument("--account", action="store_true")
    args = parser.parse_args()
    try:
        if args.account:
            raw = nai.http_transport(nai.ACCOUNT_URL, nai.load_token(TOKEN_FILE))
            print(json.dumps(nai.account_summary(raw)))
            return 0
        if args.job is None:
            parser.error("a job file is required")
        job = nai.Job.model_validate_json(args.job.read_text(encoding="utf-8"))
        if job.inpaint is not None:  # inpaint paths are relative to the job file
            base = args.job.parent
            job = job.model_copy(update={"inpaint": job.inpaint.model_copy(update={
                "image": base / job.inpaint.image, "mask": base / job.inpaint.mask})})
        out_dir = args.job.parent / job.name
        token = "" if args.dry_run else nai.load_token(TOKEN_FILE)
        runner = nai.Runner(out_dir=out_dir, ledger=nai.Ledger(STATE_DIR / "ledger.jsonl"), token=token,
                            max_images=args.max_images, allow_anlas=args.allow_anlas, dry_run=args.dry_run,
                            lock_dir=STATE_DIR)
        for result in runner.run(job):
            print(f"{result.status:10} seed={result.seed} {result.path or ''}")
        return 0
    except (nai.NovelAIError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
