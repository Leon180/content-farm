"""Puppet CLI: ``build`` (PSD -> puppet bundle) and ``demo`` (PSD + voice -> portrait mp4).

    python -m content_farm.puppet demo --psd presenter.psd --audio a.wav --audio b.wav --out demo.mp4

``demo`` writes its working files next to the mp4 (``<out stem>_work/``):
the bundle, the staged page, the joined voice track and ``track.json``, so the
same performance can be replayed live in a browser (see README).
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from content_farm.puppet.behavior import Act, performance_tracks
from content_farm.puppet.bundle import write_bundle
from content_farm.puppet.psd_layers import load_psd
from content_farm.puppet.render import (
    SAMPLE_RATE, decode_audio, join_audio, render_video, stage_page, write_track, write_wav,
)
from content_farm.puppet.rig import build_puppet

logger = logging.getLogger(__name__)

SMILE = {"ParamEyeLSmile": 0.85, "ParamEyeRSmile": 0.85, "ParamMouthForm": 0.7}


def demo_acts(duration: float) -> list[Act]:
    """A wave hello, a point towards the cat's side, a thinking pose near the end."""
    acts = [Act(0.3, 2.3, {"ParamArmR": 1.0, "ParamAngleZ": 8.0, **SMILE})]
    if duration > 8:
        acts.append(Act(duration * 0.42, duration * 0.42 + 2.2,
                        {"ParamArmR": 0.75, "ParamAngleX": -12.0, "ParamEyeBallX": -0.6}))
    if duration > 12:
        acts.append(Act(duration - 3.6, duration - 1.2,
                        {"ParamArmR": 0.5, "ParamAngleZ": 9.0, "ParamEyeBallY": 0.5, "ParamEyeBallX": 0.3}))
    return acts


def cmd_build(args: argparse.Namespace) -> int:
    path = write_bundle(build_puppet(load_psd(args.psd)), args.out)
    print(path)
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    work = args.out.with_name(f"{args.out.stem}_work")
    stage = work / "web"
    bundle = write_bundle(build_puppet(load_psd(args.psd)), stage / "bundle").parent
    stage_page(stage, bundle)
    voice = None
    samples = None
    if args.audio:
        samples = join_audio([decode_audio(a) for a in args.audio], args.lead_in, args.gap, args.tail)
        voice = write_wav(stage / "voice.wav", samples)
    duration = len(samples) / SAMPLE_RATE if samples is not None else args.seconds
    n = int(duration * args.fps)
    tracks = performance_tracks(n, args.fps, samples, SAMPLE_RATE, demo_acts(duration), seed=args.seed)
    write_track(stage / "track.json", tracks, args.fps)
    render_video(stage=stage, tracks=tracks, fps=args.fps, out=args.out, audio=voice)
    print(args.out)
    print(f"live replay: python -m http.server -d {stage} 8765  ->  "
          "http://127.0.0.1:8765/index.html?track=track.json&audio=voice.wav")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m content_farm.puppet", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="PSD -> puppet bundle (puppet.json + textures)")
    b.add_argument("--psd", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True, help="bundle directory")
    b.set_defaults(func=cmd_build)
    d = sub.add_parser("demo", help="PSD + voice -> rendered portrait mp4 with audio")
    d.add_argument("--psd", type=Path, required=True)
    d.add_argument("--audio", type=Path, action="append", default=[], help="voice clip(s), joined in order")
    d.add_argument("--out", type=Path, required=True, help="output .mp4")
    d.add_argument("--fps", type=int, default=30)
    d.add_argument("--seconds", type=float, default=10.0, help="length when no audio is given")
    d.add_argument("--lead-in", type=float, default=1.5, help="idle seconds before the first clip")
    d.add_argument("--gap", type=float, default=0.45)
    d.add_argument("--tail", type=float, default=2.0)
    d.add_argument("--seed", type=int, default=7)
    d.set_defaults(func=cmd_demo)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parser().parse_args(argv)
    if getattr(args, "out", None) is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        return args.func(args)
    except (FileNotFoundError, KeyError, ValueError, RuntimeError) as exc:
        logger.error("%s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
