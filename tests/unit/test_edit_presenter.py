"""Tests for the presenter layer's pure parts: spec, tracks and placement."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from content_farm.assembly.edit.layers import Window
from content_farm.assembly.edit.plan import (
    Anchor,
    EditPlan,
    PresenterSpec,
    ResolvedBeat,
    SectionTitle,
    StatCard,
    Sticker,
    Tag,
)
from content_farm.assembly.edit.presenter import (
    blink_track,
    build_tracks,
    mouth_track,
    presenter_placement,
    reaction_track,
    resolve_model,
)

SR = 48000
FPS = 30


def test_spec_defaults_and_validation() -> None:
    spec = PresenterSpec(model="a/stage.vrm")
    assert (spec.side, spec.height, spec.framing) == ("right", 0.62, "upper")
    with pytest.raises(ValidationError, match="vrm"):
        PresenterSpec(model="a/stage.glb")
    with pytest.raises(ValidationError):
        PresenterSpec(model="a.vrm", height=0.95)
    with pytest.raises(ValidationError):
        PresenterSpec(model="a.vrm", side="top")


def test_plan_presenter_is_optional() -> None:
    assert EditPlan().presenter is None
    plan = EditPlan.model_validate({"presenter": {"model": "x.vrm", "side": "left"}, "beats": []})
    assert plan.presenter.side == "left"


def test_resolve_model_prefers_run_dir_then_root(tmp_path: Path) -> None:
    run_dir, root = tmp_path / "run", tmp_path / "root"
    run_dir.mkdir()
    root.mkdir()
    (root / "m.vrm").write_bytes(b"v")
    assert resolve_model(PresenterSpec(model="m.vrm"), run_dir=run_dir, root=root) == root / "m.vrm"
    (run_dir / "m.vrm").write_bytes(b"v")
    assert resolve_model(PresenterSpec(model="m.vrm"), run_dir=run_dir, root=root) == run_dir / "m.vrm"
    with pytest.raises(FileNotFoundError, match="presenter model"):
        resolve_model(PresenterSpec(model="none.vrm"), run_dir=run_dir, root=root)


def test_mouth_track_follows_loudness() -> None:
    silent = np.zeros(SR, np.float32)
    loud = (0.3 * np.sin(np.linspace(0, 2 * np.pi * 220, SR))).astype(np.float32)
    mouth, vowel = mouth_track(np.concatenate([silent, loud]), SR, FPS, 2 * FPS)
    assert len(mouth) == len(vowel) == 2 * FPS
    assert mouth[:FPS].max() < 0.05
    assert mouth[-5:].min() > 0.9
    assert vowel[-1] >= 1


def test_mouth_track_pads_short_audio() -> None:
    mouth, _ = mouth_track(np.zeros(SR // 2, np.float32), SR, FPS, FPS)
    assert len(mouth) == FPS


def test_blink_track_is_deterministic_and_bounded() -> None:
    a, b = blink_track(10 * FPS, FPS), blink_track(10 * FPS, FPS)
    assert np.array_equal(a, b)
    assert a.max() == pytest.approx(1.0, abs=0.2) and a.min() == 0.0
    assert (a > 0.5).sum() >= 2


def _rb(beat, start: float, end: float, index: int = 0) -> ResolvedBeat:
    return ResolvedBeat(index=index, beat=beat, start=start, end=end)


def test_reaction_track_per_beat_type() -> None:
    beats = (
        _rb(SectionTitle(text="T", at=Anchor(seconds=0)), 0.0, 2.0),
        _rb(StatCard(label="L", value="V", at=Anchor(seconds=3)), 3.0, 5.0),
        _rb(Tag(text="t", at=Anchor(seconds=6)), 6.0, 7.0),
        _rb(Sticker(emoji="🔒", at=Anchor(seconds=8)), 8.0, 9.0),
    )
    expr, weight = reaction_track(beats, 10 * FPS, FPS)
    at = lambda s: int(s * FPS)  # noqa: E731
    assert expr[at(1.0)] == "happy" and weight[at(1.0)] == pytest.approx(1.0)
    assert expr[at(3.3)] == "surprised"
    assert expr[at(4.5)] == "relaxed"
    assert expr[at(6.5)] is None and weight[at(6.5)] == 0.0
    assert expr[at(8.5)] == "happy"
    assert expr[at(2.5)] is None
    assert 0 < weight[at(0.05)] < 1


def test_build_tracks_lengths() -> None:
    tracks = build_tracks(np.zeros(SR, np.float32), (), FPS, FPS)
    assert len(tracks.mouth) == len(tracks.blink) == len(tracks.expr) == FPS


def test_placement_ducks_during_card_window() -> None:
    windows = (Window(2.0, 4.0, "blur_in"),)
    idle = presenter_placement(windows, 1.0, "right", 1280, 720, 400)
    duck = presenter_placement(windows, 3.0, "right", 1280, 720, 400)
    assert idle.alpha == 1.0 and duck.alpha < 0.5
    assert duck.cx > idle.cx
    assert idle.cy == 720 - 200
    left = presenter_placement(windows, 3.0, "left", 1280, 720, 400)
    assert left.cx < presenter_placement((), 3.0, "left", 1280, 720, 400).cx


def test_build_tracks_carries_actions_and_memes() -> None:
    from content_farm.assembly.edit.plan import PresenterCue, ResolvedCue

    cue = PresenterCue(action="clap", expression="sparkle", at=Anchor(seconds=0), duration=1)
    tracks = build_tracks(np.zeros(SR, np.float32), (), FPS, FPS, cues=(ResolvedCue(0, cue, 0.0, 1.0),))
    assert tracks.action[FPS // 2] == "clap" and tracks.meme[FPS // 2] == "sparkle"
    assert len(tracks.action_weight) == len(tracks.action_phase) == len(tracks.meme_weight) == FPS
