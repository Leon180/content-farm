"""Keyform builders, the rig assembly on synthetic art, evaluation, physics and idle behaviour."""

from __future__ import annotations

import json

import numpy as np
import pytest

from content_farm.puppet import keyforms as kf
from content_farm.puppet.behavior import Act, apply_acts, blink_track, idle_tracks, performance_tracks
from content_farm.puppet.bundle import puppet_document
from content_farm.puppet.evaluate import deform_layer, opacity
from content_farm.puppet.physics import hair_tracks
from content_farm.puppet.poses import SWING_PARAM
from content_farm.puppet.psd_layers import ArtDocument, ArtLayer, pad_rgba
from content_farm.puppet.rig import LAYERS, PARAMS, build_puppet, layer_id

HEAD = kf.HeadGeometry(cx=100, cy=100, rx=50, ry=60)


def test_keyform_interpolates_and_clamps():
    a = np.array([[2.0, 0.0]])
    k = kf.Keyform("P", (-1.0, 0.0, 1.0), (-a, None, a))
    np.testing.assert_allclose(k.at(0.5, 1), a / 2)
    np.testing.assert_allclose(k.at(-0.25, 1), -a / 4)
    np.testing.assert_allclose(k.at(5.0, 1), a)
    np.testing.assert_allclose(k.at(0.0, 1), 0)


def test_keyform_rejects_bad_keys():
    with pytest.raises(ValueError):
        kf.Keyform("P", (1.0, 0.0), (None, None))
    with pytest.raises(ValueError):
        kf.Keyform("P", (0.0,), (None,))


def test_head_turn_parallax_front_moves_more_than_back():
    v = np.array([[100.0, 100.0]])
    front = kf.head_turn(v, HEAD, kf.Depth(1.0, 0.14), np.radians(10), "x").at(30, 1)
    face = kf.head_turn(v, HEAD, kf.Depth(1.0, 0.0), np.radians(10), "x").at(30, 1)
    back = kf.head_turn(v, HEAD, kf.Depth(-0.25, 0.0), np.radians(10), "x").at(30, 1)
    assert front[0, 0] > face[0, 0] > 0 > back[0, 0]
    assert front[0, 1] == 0


def test_head_turn_is_antisymmetric_and_nod_moves_face_up():
    v = np.array([[120.0, 90.0]])
    turn = kf.head_turn(v, HEAD, kf.Depth(1.0, 0.0), np.radians(10), "x")
    np.testing.assert_allclose(turn.at(30, 1)[0, 0], -turn.at(-30, 1)[0, 0], rtol=0.2)
    nod = kf.head_turn(v, HEAD, kf.Depth(1.0, 0.0), np.radians(8), "y").at(30, 1)
    assert nod[0, 1] < 0 and nod[0, 0] == 0


def test_blink_collapses_eye_onto_lid_line():
    eye = (0.0, 0.0, 40.0, 20.0)
    v = np.array([[20.0, 0.0], [20.0, 20.0], [0.0, 10.0]])
    closed = v + kf.blink(v, eye, "ParamEyeLOpen", 0.0).at(0.0, 3)
    assert abs(closed[0, 1] - closed[1, 1]) < 1e-9        # top and bottom meet
    assert closed[0, 1] > closed[2, 1]                     # centre sits lower: curved lid
    np.testing.assert_allclose(kf.blink(v, eye, "ParamEyeLOpen", 0.0).at(1.0, 3), 0)


def test_hair_swing_keeps_roots_and_moves_tips():
    v = np.array([[0.0, 100.0], [0.0, 200.0]])
    off = kf.hair_swing(v, "ParamHairFront", root_y=100, tip_y=200, amp=10).at(1.0, 2)
    np.testing.assert_allclose(off[0], 0)
    assert off[1, 0] == pytest.approx(10)


def test_mouth_open_squashes_when_closed():
    box = (0.0, 0.0, 20.0, 20.0)
    v = np.array([[10.0, 0.0], [10.0, 20.0]])
    closed = v + kf.mouth_open(v, box).at(0.0, 2)
    assert closed[1, 1] - closed[0, 1] == pytest.approx(2.0)


def _blob(x0, y0, x1, y1, w=400, h=900) -> ArtLayer:
    rgba = np.zeros((y1 - y0, x1 - x0, 4), np.uint8)
    rgba[..., :3], rgba[..., 3] = 128, 255
    return ArtLayer("", x0 - 4, y0 - 4, pad_rgba(rgba), None)


def synthetic_doc() -> ArtDocument:
    """Every rigged layer as a rectangle roughly where the real art puts it."""
    places = {"hair_back": (120, 20, 280, 220), "face": (140, 60, 260, 210),
              "body (arms + head cleared)": (130, 200, 270, 880),
              "eye_L_white": (210, 120, 240, 132), "eye_R_white": (160, 120, 190, 132),
              "mouth_a_cavity": (192, 180, 208, 192), "mouth_a_line": (192, 180, 208, 190)}
    layers = {}
    for name in LAYERS:
        box = places.get(name, (150, 100, 250, 400) if "arm" in name else (170, 80, 230, 200))
        art = _blob(*box)
        clip = "eye_L_white" if name == "eye_L_iris" else "eye_R_white" if name == "eye_R_iris" else None
        layers[name] = ArtLayer(name, art.left, art.top, art.rgba, clip)
    return ArtDocument(400, 900, layers)


@pytest.fixture(scope="module")
def puppet():
    return build_puppet(synthetic_doc())


def test_build_puppet_rigs_every_layer(puppet):
    ids = [layer.id for layer in puppet.layers]
    assert ids == [layer_id(n) for n in LAYERS]
    by_id = {layer.id: layer for layer in puppet.layers}
    assert by_id["eye_L_iris"].clip == "eye_L_white"
    assert {k.param for k in by_id["eye_L_iris"].keyforms} >= {"ParamEyeBallX", "ParamEyeLOpen", "ParamAngleX"}
    assert by_id["arm_wave"].switch == "arm_pose" and by_id["arms_cheer"].switch is None
    used = {k.param for layer in puppet.layers for k in layer.keyforms}
    assert used <= set(PARAMS) | {SWING_PARAM}


def test_rest_pose_matches_rest_mesh(puppet):
    rest = {name: spec[1] for name, spec in PARAMS.items()}
    for layer in puppet.layers:
        if opacity(layer.opacity, rest, puppet) == 0:   # hidden at rest (open mouth): may sit squashed
            continue
        np.testing.assert_allclose(deform_layer(puppet, layer, rest), layer.mesh.vertices, atol=1e-6)


def test_head_tilt_rotates_head_about_neck_but_not_body(puppet):
    by_id = {layer.id: layer for layer in puppet.layers}
    face, body = by_id["face"], by_id["body"]
    tilted = deform_layer(puppet, face, {"ParamAngleZ": 20})
    assert not np.allclose(tilted, face.mesh.vertices)
    np.testing.assert_allclose(deform_layer(puppet, body, {"ParamAngleZ": 20}), body.mesh.vertices)


def test_opacity_rules(puppet):
    by_id = {layer.id: layer for layer in puppet.layers}
    assert opacity(by_id["eyes_closed"].opacity, {"ParamEyeLOpen": 0, "ParamEyeROpen": 1}, puppet) == 1.0
    assert opacity(by_id["eyes_closed"].opacity, {}, puppet) == 0.0
    assert opacity(by_id["mouth_a_line"].opacity, {"ParamMouthOpenY": 0.06}, puppet) == pytest.approx(0.5)


@pytest.mark.parametrize(("form", "shown"), [(-1.0, "o"), (0.0, "a"), (1.0, "smile")])
def test_mouth_form_picks_one_open_shape(puppet, form, shown):
    by_id = {layer.id: layer for layer in puppet.layers}
    params = {"ParamMouthOpenY": 1.0, "ParamMouthForm": form}
    for shape in ("a", "o", "smile"):
        expected = 1.0 if shape == shown else 0.0
        assert opacity(by_id[f"mouth_{shape}_cavity"].opacity, params, puppet) == pytest.approx(expected)
    closed = {"ParamMouthOpenY": 0.0, "ParamMouthForm": form}
    assert opacity(by_id[f"mouth_{shown}_cavity"].opacity, closed, puppet) == 0.0


def test_document_is_json_serialisable(puppet):
    doc = json.loads(json.dumps(puppet_document(puppet)))
    assert doc["version"] == 1 and len(doc["layers"]) == len(LAYERS)
    layer = doc["layers"][0]
    assert len(layer["vertices"]) == len(layer["uvs"])
    assert doc["switches"][0]["overrides"] == ["arms_chest_mug", "arms_cheer"]


def test_blinks_are_brief_and_spaced():
    eyes = blink_track(30 * 60, 30, np.random.default_rng(1))
    closed = eyes < 0.5
    starts = np.flatnonzero(np.diff(closed.astype(int)) == 1)
    assert 8 <= len(starts) <= 35
    assert closed.mean() < 0.06


def test_idle_tracks_are_alive_and_deterministic():
    a, b = idle_tracks(300, 30, seed=3), idle_tracks(300, 30, seed=3)
    for name in ("ParamAngleX", "ParamBreath", "ParamBodyAngleZ", "ParamEyeBallX"):
        assert np.ptp(a[name]) > 0.05
        np.testing.assert_array_equal(a[name], b[name])


def test_hair_trails_a_head_turn_then_settles():
    n = 120
    angle = np.where(np.arange(n) >= 10, 20.0, 0.0)
    hair = hair_tracks({"ParamAngleX": angle}, 30)["ParamHairFront"]
    assert hair[12] < -0.1           # trails behind the turn
    assert abs(hair[-1]) < 0.02      # settles


def test_acts_switch_poses_without_blending():
    tracks = {"ParamArmR": np.zeros(60), "ParamMouthForm": np.zeros(60)}
    out = apply_acts(tracks, [Act(0.5, 1.5, {"ParamArmR": 1.0, "ParamMouthForm": 0.8})], 30)
    assert set(np.unique(out["ParamArmR"])) <= {0.0, 1.0}
    assert 0 < out["ParamMouthForm"][17] < 0.8


def test_performance_speech_opens_mouth_only_while_talking():
    fps, sr = 30, 48000
    t = np.arange(sr * 2) / sr
    voice = np.where(t >= 1.0, 0.3 * np.sin(2 * np.pi * 220 * t), 0.0).astype(np.float32)
    tracks = performance_tracks(60, fps, voice, sr)
    assert tracks["ParamMouthOpenY"][:25].max() < 0.05
    assert tracks["ParamMouthOpenY"][35:].max() > 0.3
    for name, values in tracks.items():
        lo, _, hi = PARAMS[name]
        assert values.min() >= lo and values.max() <= hi
