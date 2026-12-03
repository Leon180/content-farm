"""Tests for the edit plan: parsing, anchors, and resolving beats to seconds."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from content_farm.assembly.edit.plan import (
    Anchor,
    EditPlan,
    SectionTitle,
    StatCard,
    Tag,
    default_plan,
    load_plan,
    resolve_beats,
    save_plan,
    scene_timing,
)

SCENE_STARTS = {1: 0.0, 2: 5.0, 3: 12.0}
SCENE_DURATIONS = {1: 5.0, 2: 7.0, 3: 8.0}
NARRATIONS = {1: "開場白一句話。", 2: "發售日是十一月，平台是主機。", 3: "最後一段收尾。"}
SRT = (
    (0.2, 4.8, "開場白一句話。"),
    (5.1, 8.0, "發售日是十一月，"),
    (8.2, 11.9, "平台是\n主機。"),
    (12.1, 19.8, "最後一段收尾。"),
)


def _resolve(plan: EditPlan, total: float = 20.0):
    return resolve_beats(
        plan,
        scene_starts=SCENE_STARTS,
        scene_durations=SCENE_DURATIONS,
        narrations=NARRATIONS,
        srt_entries=SRT,
        total=total,
    )


def test_parses_every_beat_type(tmp_path: Path) -> None:
    raw = {"beats": [
        {"type": "section_title", "text": "基本資訊", "at": {"scene": 2}},
        {"type": "stat_card", "label": "發售日", "value": "2026.11.19", "at": {"seconds": 3}},
        {"type": "duo_card", "label": "主角", "left": ["A", "甲"], "right": ["B", "乙"], "at": {"seconds": 4}},
        {"type": "tag", "text": "VICE CITY", "at": {"seconds": 5}, "duration": 2},
        {"type": "sticker", "emoji": "🔒", "at": {"scene": 3, "cue": "收尾"}},
    ]}
    path = tmp_path / "edit_plan.json"
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    plan = load_plan(path)
    assert [b.type for b in plan.beats] == ["section_title", "stat_card", "duo_card", "tag", "sticker"]


def test_rejects_unknown_beat_type() -> None:
    with pytest.raises(ValidationError):
        EditPlan.model_validate({"beats": [{"type": "explosion", "at": {"seconds": 1}}]})


def test_anchor_needs_exactly_one_of_seconds_or_scene() -> None:
    with pytest.raises(ValidationError):
        Anchor(seconds=1.0, scene=2)
    with pytest.raises(ValidationError):
        Anchor()
    with pytest.raises(ValidationError):
        Anchor(seconds=1.0, cue="x")


def test_seconds_anchor_resolves_directly() -> None:
    plan = EditPlan(beats=(Tag(text="T", at=Anchor(seconds=6.5), duration=2.0),))
    (beat,) = _resolve(plan)
    assert beat.start == pytest.approx(6.5)
    assert beat.end == pytest.approx(8.5)


def test_scene_anchor_uses_scene_start() -> None:
    plan = EditPlan(beats=(SectionTitle(text="S", at=Anchor(scene=3)),))
    (beat,) = _resolve(plan)
    assert beat.start == pytest.approx(12.0)


def test_cue_found_in_subtitle_entry_inside_scene() -> None:
    plan = EditPlan(beats=(Tag(text="T", at=Anchor(scene=2, cue="主機")),))
    (beat,) = _resolve(plan)
    # "平台是主機。" entry starts 8.2 and runs 3.7 s; "主機" sits at char 3 of 6
    assert beat.start == pytest.approx(8.2 + 3.7 * 3 / 6)


def test_cue_missing_from_srt_falls_back_to_narration_position() -> None:
    srt_without_scene_2 = (SRT[0], SRT[3])
    plan = EditPlan(beats=(Tag(text="T", at=Anchor(scene=2, cue="平台")),))
    (beat,) = resolve_beats(
        plan,
        scene_starts=SCENE_STARTS,
        scene_durations=SCENE_DURATIONS,
        narrations=NARRATIONS,
        srt_entries=srt_without_scene_2,
        total=20.0,
    )
    idx = NARRATIONS[2].index("平台")
    assert beat.start == pytest.approx(5.0 + 7.0 * idx / len(NARRATIONS[2]))


def test_cue_not_found_anywhere_raises_with_beat_index() -> None:
    plan = EditPlan(beats=(
        Tag(text="ok", at=Anchor(seconds=1.0)),
        Tag(text="bad", at=Anchor(scene=2, cue="不存在")),
    ))
    with pytest.raises(ValueError, match="beat 1"):
        _resolve(plan)


def test_unknown_scene_raises_with_beat_index() -> None:
    plan = EditPlan(beats=(SectionTitle(text="S", at=Anchor(scene=9)),))
    with pytest.raises(ValueError, match="beat 0.*scene 9"):
        _resolve(plan)


def test_beat_past_end_raises_and_end_is_clamped() -> None:
    with pytest.raises(ValueError, match="beat 0"):
        _resolve(EditPlan(beats=(Tag(text="T", at=Anchor(seconds=25.0)),)))
    (beat,) = _resolve(EditPlan(beats=(Tag(text="T", at=Anchor(seconds=19.0), duration=3.0),)))
    assert beat.end == pytest.approx(20.0)


def test_resolved_beats_are_sorted_by_start() -> None:
    plan = EditPlan(beats=(
        Tag(text="late", at=Anchor(seconds=10.0)),
        StatCard(label="L", value="V", at=Anchor(seconds=2.0)),
    ))
    assert [b.start for b in _resolve(plan)] == [2.0, 10.0]


class _Chapter:
    def __init__(self, number: int, title: str) -> None:
        self.chapter_number, self.title = number, title


class _Scene:
    def __init__(self, number: int, chapter: int | None) -> None:
        self.scene_number, self.chapter_number = number, chapter


class _Script:
    def __init__(self, scenes, chapters) -> None:
        self.scenes, self.chapters = tuple(scenes), tuple(chapters)


def test_default_plan_has_one_title_per_chapter_at_its_first_scene() -> None:
    script = _Script(
        scenes=[_Scene(1, 1), _Scene(2, 1), _Scene(3, 2), _Scene(4, 2)],
        chapters=[_Chapter(1, "開場"), _Chapter(2, "第二章")],
    )
    plan = default_plan(script)
    assert [(b.text, b.at.scene) for b in plan.beats] == [("開場", 1), ("第二章", 3)]


def test_default_plan_is_empty_without_chapters() -> None:
    assert default_plan(_Script(scenes=[_Scene(1, None)], chapters=[])).beats == ()


def test_save_then_load_round_trips(tmp_path: Path) -> None:
    plan = EditPlan(beats=(SectionTitle(text="章節", at=Anchor(scene=1)),))
    path = tmp_path / "edit_plan.json"
    save_plan(plan, path)
    assert "章節" in path.read_text(encoding="utf-8")
    assert load_plan(path) == plan


class _Segment:
    def __init__(self, number: int, duration: float) -> None:
        self.scene_number, self.duration_seconds = number, duration


def test_scene_timing_sums_durations_in_scene_order() -> None:
    starts, durations = scene_timing([_Segment(2, 3.0), _Segment(1, 2.5), _Segment(3, 4.0)])
    assert starts == {1: 0.0, 2: 2.5, 3: 5.5}
    assert durations == {1: 2.5, 2: 3.0, 3: 4.0}


def test_save_then_load_keeps_presenter_with_cues(tmp_path: Path) -> None:
    from content_farm.assembly.edit.plan import PresenterCue, PresenterSpec

    presenter = PresenterSpec(
        model="m.vrm", side="left",
        cues=(PresenterCue(action="clap", expression="smug", at=Anchor(seconds=1.0)),),
    )
    plan = EditPlan(presenter=presenter, beats=(SectionTitle(text="章節", at=Anchor(scene=1)),))
    path = tmp_path / "edit_plan.json"
    save_plan(plan, path)
    assert load_plan(path) == plan
