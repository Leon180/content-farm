"""Presenter cues: schema, anchor resolution, and the action / meme tracks."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from content_farm.assembly.edit.plan import (
    Anchor,
    EditPlan,
    PresenterCue,
    PresenterSpec,
    ResolvedBeat,
    ResolvedCue,
    SectionTitle,
    StatCard,
    Sticker,
    Tag,
    resolve_cues,
)
from content_farm.assembly.edit.presenter_actions import action_track, meme_track

FPS = 30


def test_cue_needs_action_or_expression() -> None:
    with pytest.raises(ValidationError, match="action.*expression"):
        PresenterCue(at=Anchor(seconds=1))
    with pytest.raises(ValidationError):
        PresenterCue(action="moonwalk", at=Anchor(seconds=1))
    with pytest.raises(ValidationError):
        PresenterCue(expression="clap", at=Anchor(seconds=1))
    with pytest.raises(ValidationError):
        PresenterCue(action="clap", at=Anchor(seconds=1), duration=20)
    cue = PresenterCue(expression="smug", at=Anchor(seconds=1))
    assert cue.action is None and cue.duration == 2.5


def test_presenter_cues_default_empty() -> None:
    assert PresenterSpec(model="a.vrm").cues == ()


def _plan(*cues: PresenterCue) -> EditPlan:
    return EditPlan(presenter=PresenterSpec(model="a.vrm", cues=cues))


def _resolve(plan: EditPlan, total: float = 20.0):
    return resolve_cues(
        plan, scene_starts={1: 0.0, 2: 10.0}, scene_durations={1: 10.0, 2: 10.0},
        narrations={1: "開場白", 2: "我們認真看"}, srt_entries=[(10.0, 14.0, "我們認真看")], total=total,
    )


def test_resolve_cues_places_and_sorts() -> None:
    cues = _resolve(_plan(
        PresenterCue(action="clap", at=Anchor(scene=2, cue="認真"), duration=3),
        PresenterCue(expression="wink", at=Anchor(seconds=1.0), duration=30 / 10),
    ))
    assert [c.index for c in cues] == [1, 0]
    assert cues[1].start == pytest.approx(11.6) and cues[1].end == pytest.approx(14.6)


def test_resolve_cues_clamps_to_total_and_names_errors() -> None:
    (cue,) = _resolve(_plan(PresenterCue(action="nod", at=Anchor(seconds=19.0), duration=5)))
    assert cue.end == 20.0
    with pytest.raises(ValueError, match="presenter cue 0.*scene 9"):
        _resolve(_plan(PresenterCue(action="nod", at=Anchor(scene=9))))
    with pytest.raises(ValueError, match="presenter cue 0"):
        _resolve(_plan(PresenterCue(action="nod", at=Anchor(seconds=25.0))))
    assert _resolve(EditPlan()) == ()


def _rb(beat, start: float, end: float) -> ResolvedBeat:
    return ResolvedBeat(index=0, beat=beat, start=start, end=end)


def _rc(start: float, end: float, action=None, expression=None, index: int = 0) -> ResolvedCue:
    cue = PresenterCue(action=action, expression=expression, at=Anchor(seconds=start), duration=end - start)
    return ResolvedCue(index=index, cue=cue, start=start, end=end)


def at(s: float) -> int:
    return int(s * FPS)


def test_action_track_auto_actions_per_beat() -> None:
    beats = (
        _rb(SectionTitle(text="T", at=Anchor(seconds=0)), 0.0, 2.0),
        _rb(StatCard(label="L", value="V", at=Anchor(seconds=3)), 3.0, 6.0),
        _rb(Tag(text="t", at=Anchor(seconds=7)), 7.0, 8.0),
        _rb(Sticker(emoji="🔒", at=Anchor(seconds=9)), 9.0, 10.0),
    )
    action, weight, phase = action_track((), beats, 11 * FPS, FPS)
    assert action[at(1.0)] == "wave" and weight[at(1.0)] == pytest.approx(1.0)
    assert action[at(3.5)] == "think" and action[at(5.5)] == "nod"
    assert action[at(7.5)] is None and weight[at(7.5)] == 0.0
    assert action[at(9.5)] == "clap"
    assert 0 < weight[at(0.05)] < 1
    assert all(0.0 <= w <= 1.0 for w in weight)


def test_explicit_cue_overrides_auto_and_phase_runs_forward() -> None:
    beats = (_rb(Sticker(emoji="🔒", at=Anchor(seconds=1)), 1.0, 3.0),)
    action, _, phase = action_track((_rc(0.5, 4.5, action="serious_study"),), beats, 5 * FPS, FPS)
    span = range(at(0.5), at(4.5))
    assert {action[i] for i in span} == {"serious_study"}
    values = [phase[i] for i in span]
    assert values == sorted(values) and values[0] == pytest.approx(0.0) and values[-1] < 1.0


def test_expression_only_cue_leaves_actions_alone() -> None:
    action, _, _ = action_track((_rc(0.0, 2.0, expression="smug"),), (), 3 * FPS, FPS)
    assert set(action) == {None}


def test_meme_track_from_cues_and_action_defaults() -> None:
    cues = (
        _rc(0.0, 2.0, expression="smug"),
        _rc(3.0, 5.0, action="serious_study"),
        _rc(6.0, 7.0, action="clap"),
    )
    meme, weight = meme_track(cues, 8 * FPS, FPS)
    assert meme[at(1.0)] == "smug" and weight[at(1.0)] == pytest.approx(1.0)
    assert meme[at(4.0)] == "serious"
    assert meme[at(6.5)] is None and weight[at(6.5)] == 0.0
    assert meme[at(2.5)] is None
