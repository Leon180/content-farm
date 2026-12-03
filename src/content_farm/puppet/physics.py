"""Hair physics: one damped spring per hair group, fed by head and body motion, sampled per frame.

Each group's virtual tip chases a weighted mix of the head/body angles; the
output parameter is how far the tip lags behind (so hair trails a turn and
overshoots when it stops) plus a static share of the head tilt (hair keeps
hanging down while the head leans). Runs offline over whole tracks so the
renderer only applies the resulting ``ParamHair*`` values.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

SUBSTEPS = 4


@dataclass(frozen=True)
class Spring:
    output: str
    stiffness: float       # 1/s^2
    damping: float         # 1/s
    gain: float            # output per degree of lag
    tilt: float            # static output per degree of ParamAngleZ
    weights: tuple[tuple[str, float], ...]


SPRINGS = (
    Spring("ParamHairFront", 160.0, 9.0, 0.10, -0.012,
           (("ParamAngleX", 1.0), ("ParamAngleZ", 0.8), ("ParamBodyAngleX", 2.0), ("ParamBodyAngleZ", 1.5))),
    Spring("ParamHairSide", 70.0, 5.0, 0.09, -0.02,
           (("ParamAngleX", 1.0), ("ParamAngleZ", 1.0), ("ParamBodyAngleX", 2.0), ("ParamBodyAngleZ", 2.0))),
    Spring("ParamHairBack", 45.0, 4.0, 0.07, -0.015,
           (("ParamAngleX", 0.8), ("ParamAngleZ", 1.0), ("ParamBodyAngleX", 2.5), ("ParamBodyAngleZ", 2.0))),
)


def drive(tracks: Mapping[str, np.ndarray], spring: Spring, n: int) -> np.ndarray:
    total = np.zeros(n)
    for name, weight in spring.weights:
        if name in tracks:
            total = total + weight * np.asarray(tracks[name], dtype=float)
    return total


def simulate(target: np.ndarray, spring: Spring, fps: int) -> np.ndarray:
    """Tip position following ``target`` (semi-implicit Euler, a few substeps per frame)."""
    dt = 1.0 / (fps * SUBSTEPS)
    pos, vel = float(target[0]) if len(target) else 0.0, 0.0
    out = np.empty(len(target))
    for i, goal in enumerate(target):
        for _ in range(SUBSTEPS):
            vel += (spring.stiffness * (goal - pos) - spring.damping * vel) * dt
            pos += vel * dt
        out[i] = pos
    return out


def hair_tracks(tracks: Mapping[str, np.ndarray], fps: int) -> dict[str, np.ndarray]:
    """``ParamHair*`` tracks (clipped to -1..1) for the given angle tracks."""
    lengths = {len(v) for v in tracks.values()}
    if len(lengths) > 1:
        raise ValueError("all input tracks must have the same length")
    n = lengths.pop() if lengths else 0
    tilt = np.asarray(tracks.get("ParamAngleZ", np.zeros(n)), dtype=float)
    out = {}
    for spring in SPRINGS:
        target = drive(tracks, spring, n)
        lag = simulate(target, spring, fps) - target
        out[spring.output] = np.clip(lag * spring.gain + tilt * spring.tilt, -1, 1)
    return out
