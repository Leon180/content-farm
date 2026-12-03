"""Arm-pose in-betweens and hand motion, measured from how each pose layer differs from ``arm_down``.

The pose layers were inpainted on one base image, so the pixels where a pose
differs from the down pose are (mostly) its arm. For each side of the body we
find that arm, the shoulder it hangs from, and the angle between it and the
down arm. A ``SWING_PARAM`` keyform then rotates the arm back towards the down
position (0) from its drawn pose (1); the renderer sweeps it during a pose
change so the arm travels instead of popping. It is a 2D approximation: arms
that cross the torso smear a little mid-swing, which the cross-fade hides.

``split_pose`` cuts the measured arm out of a pose layer into its own "limb"
layer (the hole in the torso is filled from the down pose), so the limb can
swing rigidly with ``rigid_swing_keyform``: whole triangles rotate, nothing
stretches.

``hand_wave`` rocks the open hand of the wave pose about the wrist.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from content_farm.puppet.keyforms import Keyform
from content_farm.puppet.psd_layers import ArtLayer

SWING_PARAM = "@swing"            # set per layer by the renderer during pose changes (rest = 1)
SWING_KEYS = (0.0, 0.25, 0.5, 0.75, 1.0)
DIFF_MIN = 60                     # premultiplied colour difference that counts as "changed"
SOLID = 128
MIN_ARM_PIXELS = 3000
SHOULDER_REACH = 260              # an arm blob must come this close to its shoulder, pixels
LIMB_GROW = 6                     # pixels added around the measured arm so its outline comes along
LIMB_REACH = 30                   # changed pixels this close to the arm (line art, fingertips) go with it


@dataclass(frozen=True)
class ArmSwing:
    pivot: tuple[float, float]    # shoulder, canvas pixels
    angle: float                  # radians from the down arm to the drawn arm
    limb: np.ndarray              # (h, w) bool, the arm cut out for a rigid swing


def aligned(layer: ArtLayer, frame: ArtLayer) -> np.ndarray:
    """``layer``'s RGBA resampled into ``frame``'s pixel grid (zeros outside ``layer``)."""
    out = np.zeros(frame.rgba.shape, dtype=np.uint8)
    h, w = out.shape[:2]
    dx, dy = layer.left - frame.left, layer.top - frame.top
    x0, y0 = max(dx, 0), max(dy, 0)
    x1, y1 = min(dx + layer.rgba.shape[1], w), min(dy + layer.rgba.shape[0], h)
    if x1 > x0 and y1 > y0:
        out[y0:y1, x0:x1] = layer.rgba[y0 - dy: y1 - dy, x0 - dx: x1 - dx]
    return out


def _premultiplied(rgba: np.ndarray) -> np.ndarray:
    return rgba[..., :3].astype(np.int32) * rgba[..., 3:4] // 255


def changed(pose: ArtLayer, base: ArtLayer) -> np.ndarray:
    """Pixels where ``pose`` visibly differs from ``base``."""
    other = aligned(base, pose)
    return np.abs(_premultiplied(pose.rgba) - _premultiplied(other)).max(axis=2) > DIFF_MIN


def changed_masks(pose: ArtLayer, base: ArtLayer) -> tuple[np.ndarray, np.ndarray]:
    """(pose arm, base arm): changed pixels solid in the pose, and changed pixels solid in the base."""
    diff = changed(pose, base)
    return diff & (pose.alpha >= SOLID), diff & (aligned(base, pose)[..., 3] >= SOLID)


def _centroid(mask: np.ndarray, layer: ArtLayer) -> tuple[float, float]:
    ys, xs = np.nonzero(mask)
    return layer.left + float(xs.mean()), layer.top + float(ys.mean())


def _angle(point: tuple[float, float], pivot: tuple[float, float]) -> float:
    return math.atan2(point[1] - pivot[1], point[0] - pivot[0])


def attached_blobs(mask: np.ndarray, layer: ArtLayer, pivot: tuple[float, float]) -> np.ndarray:
    """Solid parts of ``mask`` (thin line-art differences opened away) that reach the shoulder."""
    solid = ndimage.binary_opening(mask, iterations=3)
    labels, count = ndimage.label(solid)
    if count == 0:
        return solid
    rows, cols = np.indices(mask.shape)
    near = np.hypot(cols + layer.left - pivot[0], rows + layer.top - pivot[1]) <= SHOULDER_REACH
    keep = [k for k in range(1, count + 1) if (near & (labels == k)).any()]
    return np.isin(labels, keep)


def largest_blob(mask: np.ndarray) -> np.ndarray:
    """The biggest solid blob of ``mask`` after opening away thin line-art differences."""
    labels, count = ndimage.label(ndimage.binary_opening(mask, iterations=3))
    if count == 0:
        return np.zeros_like(mask)
    sizes = ndimage.sum(np.ones_like(labels), labels, index=range(1, count + 1))
    return labels == (int(np.argmax(sizes)) + 1)


def _soft(mask: np.ndarray, grow: int = 3, sigma: float = 4.0) -> np.ndarray:
    blurred = ndimage.gaussian_filter(ndimage.binary_dilation(mask, iterations=grow).astype(float), sigma)
    return np.clip(blurred * 2.0, 0, 1)


def _limb(mine: np.ndarray, pose: ArtLayer, changed: np.ndarray) -> np.ndarray:
    """The arm plus its outline: anything that differs from the base close to the solid arm."""
    grown = ndimage.binary_fill_holes(ndimage.binary_dilation(mine, iterations=LIMB_GROW))
    near = ndimage.binary_dilation(grown, iterations=LIMB_REACH)
    return (grown | (changed & near)) & (pose.alpha > 0)


def arm_swings(pose: ArtLayer, base: ArtLayer, shoulders: tuple[tuple[float, float], ...],
               split_x: float) -> list[ArmSwing]:
    """One swing per body side whose arm differs from the base pose."""
    pose_arm, base_arm = changed_masks(pose, base)
    diff = changed(pose, base)
    cols = pose.left + np.arange(pose.alpha.shape[1])
    swings = []
    for pivot in shoulders:
        side = (cols < split_x) if pivot[0] < split_x else (cols >= split_x)
        mine = attached_blobs(pose_arm & side[None, :], pose, pivot)
        theirs = largest_blob(base_arm & side[None, :])   # only its direction matters
        if mine.sum() < MIN_ARM_PIXELS or theirs.sum() < MIN_ARM_PIXELS:
            continue
        delta = _angle(_centroid(mine, pose), pivot) - _angle(_centroid(theirs, pose), pivot)
        delta = (delta + math.pi) % (2 * math.pi) - math.pi
        swings.append(ArmSwing(pivot=pivot, angle=delta, limb=_limb(mine, pose, diff & side[None, :])))
    return swings


def sample(field: np.ndarray, layer: ArtLayer, v: np.ndarray) -> np.ndarray:
    """Values of a layer-grid ``field`` at canvas vertices ``v``."""
    c = np.clip(np.round(v[:, 0] - layer.left - 0.5).astype(int), 0, field.shape[1] - 1)
    r = np.clip(np.round(v[:, 1] - layer.top - 0.5).astype(int), 0, field.shape[0] - 1)
    return field[r, c]


def rotate(v: np.ndarray, pivot: tuple[float, float], angles: np.ndarray) -> np.ndarray:
    rel = v - np.asarray(pivot)
    c, s = np.cos(angles), np.sin(angles)
    return np.asarray(pivot) + np.stack([rel[:, 0] * c - rel[:, 1] * s, rel[:, 0] * s + rel[:, 1] * c], axis=1)


def _skin(rgba: np.ndarray) -> np.ndarray:
    r, g, b, a = (rgba[..., i].astype(int) for i in range(4))
    return (a >= 200) & (r >= 200) & (g >= 160) & (b >= 140) & (r - b >= 12)


def hand_region(pose: ArtLayer, base: ArtLayer) -> tuple[np.ndarray, tuple[float, float]] | None:
    """Soft mask of the largest bare hand in the pose's arm, and its wrist (bottom middle)."""
    pose_arm, _ = changed_masks(pose, base)
    labels, count = ndimage.label(ndimage.binary_closing(_skin(pose.rgba) & pose_arm, iterations=3))
    if count == 0:
        return None
    sizes = ndimage.sum(np.ones_like(labels), labels, index=range(1, count + 1))
    hand = labels == (int(np.argmax(sizes)) + 1)
    ys, xs = np.nonzero(hand)
    low = ys >= ys.max() - 0.15 * (ys.max() - ys.min())
    wrist = (pose.left + float(xs[low].mean()), pose.top + float(ys.max()))
    return _soft(hand, grow=4, sigma=5.0), wrist


def hand_wave(v: np.ndarray, layer: ArtLayer, base: ArtLayer, degrees: float = 14.0) -> Keyform | None:
    """ParamHandWave -1..1: the hand rocks about the wrist."""
    found = hand_region(layer, base)
    if found is None:
        return None
    field, wrist = found
    w = sample(field, layer, v) * (v[:, 1] <= wrist[1] + 4)
    angle = math.radians(degrees) * w
    left, right = rotate(v, wrist, -angle) - v, rotate(v, wrist, angle) - v
    return Keyform("ParamHandWave", (-1.0, 0.0, 1.0), (left, None, right))


def _crop(name: str, rgba: np.ndarray, left: int, top: int) -> ArtLayer:
    ys, xs = np.nonzero(rgba[..., 3])
    if len(xs) == 0:
        return ArtLayer(name, left, top, rgba[:1, :1] * 0, None)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    return ArtLayer(name, left + int(x0), top + int(y0), rgba[y0:y1, x0:x1].copy(), None)


def split_pose(pose: ArtLayer, base: ArtLayer, swings: list[ArmSwing]) -> tuple[ArtLayer, ArtLayer]:
    """(torso, limb): the limb is the swung arms cut out of ``pose``; the torso is ``pose`` with
    that hole filled from ``base`` (what shows behind the arm once it swings away)."""
    limb = np.zeros(pose.alpha.shape, dtype=bool)
    for swing in swings:
        limb |= swing.limb
    torso = np.where(limb[..., None], aligned(base, pose), pose.rgba)
    cut = np.where(limb[..., None], pose.rgba, 0).astype(np.uint8)
    return (ArtLayer(pose.name, pose.left, pose.top, torso.astype(np.uint8), pose.clip_to),
            _crop(f"{pose.name}_limb", cut, pose.left, pose.top))


def rigid_swing_keyform(v: np.ndarray, swings: list[ArmSwing], split_x: float) -> Keyform | None:
    """``SWING_PARAM`` for a limb layer: every vertex turns with its side's arm, no blending."""
    if not swings:
        return None
    side = v[:, 0] < split_x
    angles = np.zeros(len(v))
    pivots = np.zeros_like(v)
    for swing in swings:
        mine = side if swing.pivot[0] < split_x else ~side
        angles[mine], pivots[mine] = swing.angle, swing.pivot
    offsets = []
    for key in SWING_KEYS:
        a = -angles * (1 - key)
        rel = v - pivots
        c, s = np.cos(a), np.sin(a)
        moved = pivots + np.stack([rel[:, 0] * c - rel[:, 1] * s, rel[:, 0] * s + rel[:, 1] * c], axis=1)
        offsets.append(None if key == 1.0 else moved - v)
    return Keyform(SWING_PARAM, SWING_KEYS, tuple(offsets))
