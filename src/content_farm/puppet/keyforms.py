"""Procedural keyforms: per-vertex offsets at parameter key values, computed from the rest mesh.

A keyform says "at ``param == keys[i]`` move every vertex by ``offsets[i]``".
The renderer interpolates linearly between neighbouring keys and adds the
results of all parameters (Live2D-style additive blending), then applies the
rigid deformer chain (body sway, head tilt). Offsets of ``None`` mean zero.

Head turn is pseudo-3D: every head vertex gets a depth from an ellipsoid fitted
to the head (``HeadGeometry``) plus a per-layer offset (``Depth``), and is
rotated about the head's vertical (turn) or horizontal (nod) axis. Layers in
front (bangs) therefore slide further than the face, and the back hair slides
the other way, which reads as parallax.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

Box = tuple[float, float, float, float]   # x0, y0, x1, y1 in canvas pixels


@dataclass(frozen=True)
class Keyform:
    param: str
    keys: tuple[float, ...]
    offsets: tuple[np.ndarray | None, ...]

    def __post_init__(self) -> None:
        if len(self.keys) != len(self.offsets) or len(self.keys) < 2:
            raise ValueError(f"{self.param}: need >= 2 keys with one offset array each")
        if list(self.keys) != sorted(self.keys):
            raise ValueError(f"{self.param}: keys must be ascending")

    def at(self, value: float, n: int) -> np.ndarray:
        """Offsets at ``value`` (clamped to the key range); the renderer does the same in JS."""
        keys = np.asarray(self.keys)
        v = float(np.clip(value, keys[0], keys[-1]))
        i = int(np.clip(np.searchsorted(keys, v, side="right") - 1, 0, len(keys) - 2))
        t = (v - keys[i]) / (keys[i + 1] - keys[i])
        a, b = (o if o is not None else np.zeros((n, 2)) for o in self.offsets[i: i + 2])
        return a * (1 - t) + b * t


@dataclass(frozen=True)
class HeadGeometry:
    cx: float
    cy: float
    rx: float
    ry: float


@dataclass(frozen=True)
class Depth:
    shell: float    # share of the ellipsoid bulge this layer follows (negative: behind the head)
    offset: float   # constant depth in head radii (positive: towards the viewer)


def head_from_box(box: Box) -> HeadGeometry:
    x0, y0, x1, y1 = box
    return HeadGeometry(cx=(x0 + x1) / 2, cy=(y0 + y1) / 2, rx=(x1 - x0) / 2, ry=(y1 - y0) / 2)


def sphere_z(v: np.ndarray, head: HeadGeometry, depth: Depth) -> np.ndarray:
    """Depth of each vertex, in pixels, towards the viewer."""
    u = (v[:, 0] - head.cx) / head.rx
    w = (v[:, 1] - head.cy) / head.ry
    bulge = np.sqrt(np.clip(1 - u * u - w * w, 0, 1))
    return head.rx * (depth.shell * bulge + depth.offset)


def _turn(v: np.ndarray, head: HeadGeometry, depth: Depth, angle: float, axis: int) -> np.ndarray:
    z = sphere_z(v, head, depth)
    centre = head.cx if axis == 0 else head.cy
    sign = 1.0 if axis == 0 else -1.0       # looking up moves the front of the face up
    moved = centre + (v[:, axis] - centre) * np.cos(angle) + sign * z * np.sin(angle)
    out = np.zeros_like(v)
    out[:, axis] = moved - v[:, axis]
    return out


def head_turn(v: np.ndarray, head: HeadGeometry, depth: Depth, max_rad: float, axis: str) -> Keyform:
    """ParamAngleX (axis ``x``, + turns towards screen right) or ParamAngleY (``y``, + looks up)."""
    ax = 0 if axis == "x" else 1
    param = "ParamAngleX" if axis == "x" else "ParamAngleY"
    return Keyform(param, (-30.0, 0.0, 30.0),
                   (_turn(v, head, depth, -max_rad, ax), None, _turn(v, head, depth, max_rad, ax)))


def blink(v: np.ndarray, eye: Box, param: str, squash: float) -> Keyform:
    """Eye open 0..1: at 0 everything collapses vertically onto a slightly curved lid line."""
    x0, y0, x1, y1 = eye
    lid_y = y0 + 0.62 * (y1 - y0)
    half = max((x1 - x0) / 2, 1.0)
    across = np.clip((v[:, 0] - (x0 + x1) / 2) / half, -1, 1)
    target_y = lid_y + (v[:, 1] - lid_y) * squash + 0.12 * (y1 - y0) * (1 - across ** 2)
    closed = np.zeros_like(v)
    closed[:, 1] = target_y - v[:, 1]
    return Keyform(param, (0.0, 1.0), (closed, None))


def eyeball(v: np.ndarray, eye: Box, reach_x: float = 0.28, reach_y: float = 0.25) -> list[Keyform]:
    """Iris translation: ParamEyeBallX (+ screen right) and ParamEyeBallY (+ up)."""
    w, h = eye[2] - eye[0], eye[3] - eye[1]
    shift_x = np.tile([reach_x * w, 0.0], (len(v), 1))
    shift_y = np.tile([0.0, -reach_y * h], (len(v), 1))
    return [Keyform("ParamEyeBallX", (-1.0, 0.0, 1.0), (-shift_x, None, shift_x)),
            Keyform("ParamEyeBallY", (-1.0, 0.0, 1.0), (-shift_y, None, shift_y))]


def brow_raise(v: np.ndarray, param: str, px: float) -> Keyform:
    """Brow Y -1..1: lowered .. raised by ``px``."""
    up = np.tile([0.0, -px], (len(v), 1))
    return Keyform(param, (-1.0, 0.0, 1.0), (-up, None, up))


def mouth_open(v: np.ndarray, mouth: Box, closed_scale: float = 0.1) -> Keyform:
    """Mouth open 0..1 on the open-mouth cavity/line: at 0 squashed onto the upper-lip line."""
    x0, y0, x1, y1 = mouth
    anchor_y, cx = y0 + 0.3 * (y1 - y0), (x0 + x1) / 2
    closed = np.stack([(v[:, 0] - cx) * -0.15, (v[:, 1] - anchor_y) * (closed_scale - 1)], axis=1)
    return Keyform("ParamMouthOpenY", (0.0, 1.0), (closed, None))


def mouth_form(v: np.ndarray, mouth: Box) -> Keyform:
    """Mouth form -1..1: narrow and round (o) .. wide (smile)."""
    x0, y0, x1, y1 = mouth
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    narrow = np.stack([(v[:, 0] - cx) * -0.4, (v[:, 1] - cy) * 0.1], axis=1)
    wide = np.stack([(v[:, 0] - cx) * 0.15, np.zeros(len(v))], axis=1)
    return Keyform("ParamMouthForm", (-1.0, 0.0, 1.0), (narrow, None, wide))


def hair_swing(v: np.ndarray, param: str, root_y: float, tip_y: float, amp: float) -> Keyform:
    """Hair -1..1: tips swing sideways by ``amp`` px (lifting a little), roots stay put."""
    w = np.clip((v[:, 1] - root_y) / max(tip_y - root_y, 1.0), 0, 1) ** 1.5
    side = np.stack([amp * w, -0.15 * amp * w * w], axis=1)
    other = np.stack([-amp * w, -0.15 * amp * w * w], axis=1)
    return Keyform(param, (-1.0, 0.0, 1.0), (other, None, side))


def breath(v: np.ndarray, chest: Box, amp: float) -> Keyform:
    """ParamBreath 0..1: the chest band rises by ``amp`` px and widens slightly."""
    x0, y0, x1, y1 = chest
    band = np.clip((v[:, 1] - y0) / max(y1 - y0, 1.0), 0, 1)
    w = np.sin(np.pi * band) * (v[:, 1] < y1)
    w = np.where(v[:, 1] < y0, 1.0, w)          # everything above the chest rides up with it
    inhale = np.stack([(v[:, 0] - (x0 + x1) / 2) * 0.012 * w, -amp * w], axis=1)
    return Keyform("ParamBreath", (0.0, 1.0), (None, inhale))
