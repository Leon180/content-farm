"""Arm-pose in-betweens and the hand wave, on synthetic arm layers."""

from __future__ import annotations

import math

import numpy as np
import pytest

from content_farm.puppet.behavior import hand_wave_track
from content_farm.puppet.poses import SWING_PARAM, arm_swings, hand_wave, rigid_swing_keyform, split_pose
from content_farm.puppet.psd_layers import ArtLayer

PIVOT = (150.0, 300.0)
SKIN = (240, 200, 180)
SLEEVE = (90, 90, 140)


def _canvas() -> np.ndarray:
    rgba = np.zeros((600, 600, 4), np.uint8)
    rgba[300:580, 300:330] = (*SLEEVE, 255)           # torso the arms share (unchanged)
    return rgba


def _arm(rgba: np.ndarray, angle: float, hand: bool = False) -> np.ndarray:
    """A thick bar from PIVOT at ``angle`` (radians, 0 = +x, pi/2 = down), with an optional hand."""
    out = rgba.copy()
    rows, cols = np.indices(out.shape[:2])
    dx, dy = cols - PIVOT[0], rows - PIVOT[1]
    along = dx * math.cos(angle) + dy * math.sin(angle)
    across = dy * math.cos(angle) - dx * math.sin(angle)
    bar = (along >= 0) & (along <= 250) & (np.abs(across) <= 16)
    out[bar] = (*SLEEVE, 255)
    if hand:
        tip = (along > 250) & (along <= 290) & (np.abs(across) <= 18)
        out[tip] = (*SKIN, 255)
    return out


def _layer(rgba: np.ndarray, name: str) -> ArtLayer:
    return ArtLayer(name, 0, 0, rgba, None)


def _swung():
    base = _layer(_arm(_canvas(), math.pi / 2), "down")
    pose = _layer(_arm(_canvas(), math.pi / 2 + math.radians(40)), "pose")   # swung towards -x
    return base, pose, arm_swings(pose, base, (PIVOT, (450.0, 300.0)), split_x=300)


def test_arm_swing_measures_the_angle_from_the_down_arm():
    _, _, swings = _swung()
    assert len(swings) == 1
    assert 30 <= math.degrees(swings[0].angle) <= 50
    assert swings[0].limb.any() and not swings[0].limb[450, 315]               # torso is not limb


def test_split_pose_cuts_the_limb_and_fills_the_torso_from_the_base():
    base, pose, swings = _swung()
    torso, limb = split_pose(pose, base, swings)
    tip = (int(PIVOT[1] + 200 * math.sin(math.pi / 2 + math.radians(40))),
           int(PIVOT[0] + 200 * math.cos(math.pi / 2 + math.radians(40))))
    assert torso.rgba[tip][3] == 0                                           # base is empty there
    assert limb.rgba[tip[0] - limb.top, tip[1] - limb.left][3] == 255
    np.testing.assert_array_equal(torso.rgba[400:500, 305:325], pose.rgba[400:500, 305:325])


def test_rigid_swing_turns_the_limb_back_down_without_stretching():
    _, _, swings = _swung()
    angle = math.pi / 2 + math.radians(40)
    v = np.array([[PIVOT[0] + r * math.cos(angle), PIVOT[1] + r * math.sin(angle)] for r in (60, 230)])
    form = rigid_swing_keyform(v, swings, split_x=300)
    assert form is not None and form.param == SWING_PARAM
    np.testing.assert_allclose(form.at(1.0, 2), 0.0)
    down = v + form.at(0.0, 2)
    assert np.abs(down[:, 0] - PIVOT[0]).max() < 50                          # back under the shoulder
    for key in (0.0, 0.5):                                                   # rigid: lengths kept
        moved = v + form.at(key, 2)
        assert np.linalg.norm(moved[1] - moved[0]) == pytest.approx(170.0)
    assert rigid_swing_keyform(v, [], split_x=300) is None


def test_no_swing_when_the_pose_matches_the_base():
    base = _layer(_arm(_canvas(), math.pi / 2), "down")
    assert arm_swings(base, base, (PIVOT,), split_x=300) == []


def test_hand_wave_rocks_the_hand_and_keeps_the_sleeve():
    base = _layer(_arm(_canvas(), math.pi / 2), "down")
    pose = _layer(_arm(_canvas(), -math.pi / 2, hand=True), "wave")       # raised, hand on top
    v = np.array([[150.5, 25.0], [150.5, 200.0]], float)    # fingertips, sleeve
    form = hand_wave(v, pose, base)
    assert form is not None and form.param == "ParamHandWave"
    left, right = form.at(-1.0, 2), form.at(1.0, 2)
    assert np.abs(left[0]).max() > 1 and np.abs(right[0]).max() > 1
    np.testing.assert_allclose(left[0], -right[0] * np.array([1, -1]), atol=2.5)   # mirror swing
    np.testing.assert_allclose(left[1], 0.0, atol=1e-6)


def test_hand_wave_track_only_while_the_wave_pose_is_up():
    fps = 30
    arm = np.r_[np.zeros(30), np.ones(90), np.zeros(60)]
    wave = hand_wave_track(arm, fps)
    assert np.abs(wave[:30]).max() == 0.0
    assert np.abs(wave[60:120]).max() > 0.8
    assert np.abs(wave[-5:]).max() < 0.1
