"""Tests for the assembly_edit pipeline stage wiring (render stubbed out)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from content_farm.assembly.edit import render
from content_farm.pipeline.stages import run_edit_assembly_stage
from content_farm.types import Orientation


def _ctx(run_dir: Path) -> SimpleNamespace:
    script = SimpleNamespace(
        scenes=(
            SimpleNamespace(scene_number=1, chapter_number=1, narration="開場。"),
            SimpleNamespace(scene_number=2, chapter_number=2, narration="第二段，有重點。"),
        ),
        chapters=(
            SimpleNamespace(chapter_number=1, title="開場"),
            SimpleNamespace(chapter_number=2, title="重點"),
        ),
        orientation=Orientation.LANDSCAPE,
    )
    voice = SimpleNamespace(
        segments=(
            SimpleNamespace(scene_number=1, duration_seconds=4.0),
            SimpleNamespace(scene_number=2, duration_seconds=6.0),
        ),
        total_duration_seconds=10.0,
        full_audio_path=str(run_dir / "audio" / "full.mp3"),
    )
    srt = run_dir / "subs.srt"
    srt.write_text("1\n00:00:04,200 --> 00:00:09,800\n第二段，有重點。\n", encoding="utf-8")
    return SimpleNamespace(
        run_dir=run_dir, script=script, voice=voice,
        subtitle=SimpleNamespace(file_path=str(srt)), assembly=None,
    )


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict:
    calls: dict = {}

    async def fake_assemble_edit(**kwargs):
        calls.update(kwargs)
        out = kwargs["output_dir"] / "edited.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"x" * 10)
        return out

    monkeypatch.setattr(render, "assemble_edit", fake_assemble_edit)
    return calls


def _container() -> SimpleNamespace:
    return SimpleNamespace(settings=SimpleNamespace(ffmpeg_path="ffmpeg"))


def test_writes_default_plan_and_resolves_chapter_titles(tmp_path: Path, captured: dict) -> None:
    ctx = _ctx(tmp_path)
    asyncio.run(run_edit_assembly_stage(ctx, _container()))

    plan = json.loads((tmp_path / "edit_plan.json").read_text(encoding="utf-8"))
    assert [b["text"] for b in plan["beats"]] == ["開場", "重點"]
    assert [(b.start, b.beat.text) for b in captured["beats"]] == [(0.0, "開場"), (4.0, "重點")]
    assert captured["orientation"] == Orientation.LANDSCAPE
    assert ctx.assembly.file_path == str(tmp_path / "assembly" / "edited.mp4")
    assert ctx.assembly.file_size_bytes == 10


def test_uses_existing_plan_with_cue_from_subtitles(tmp_path: Path, captured: dict) -> None:
    (tmp_path / "edit_plan.json").write_text(json.dumps({"beats": [
        {"type": "tag", "text": "重點", "at": {"scene": 2, "cue": "重點"}},
    ]}, ensure_ascii=False), encoding="utf-8")
    asyncio.run(run_edit_assembly_stage(_ctx(tmp_path), _container()))

    (beat,) = captured["beats"]
    assert beat.start == pytest.approx(4.2 + 5.6 * 5 / 8)


def test_bad_plan_fails_before_rendering(tmp_path: Path, captured: dict) -> None:
    (tmp_path / "edit_plan.json").write_text(
        json.dumps({"beats": [{"type": "tag", "text": "x", "at": {"scene": 7}}]}), encoding="utf-8",
    )
    with pytest.raises(ValueError, match="scene 7"):
        asyncio.run(run_edit_assembly_stage(_ctx(tmp_path), _container()))
    assert captured == {}


def test_hyperframes_backend_gets_subtitle_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from content_farm.assembly.edit import hf_render

    calls: dict = {}

    async def fake_hf(**kwargs):
        calls.update(kwargs)
        out = kwargs["output_dir"] / "edited.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"y" * 4)
        return out

    monkeypatch.setattr(hf_render, "assemble_edit_hyperframes", fake_hf)
    ctx = _ctx(tmp_path)
    asyncio.run(run_edit_assembly_stage(ctx, _container(), backend="hyperframes"))

    assert calls["subtitle_entries"] == [(4.2, 9.8, "第二段，有重點。")]
    assert [b.start for b in calls["beats"]] == [0.0, 4.0]
    assert ctx.assembly.file_size_bytes == 4


def test_unknown_backend_rejected(tmp_path: Path, captured: dict) -> None:
    with pytest.raises(ValueError, match="backend"):
        asyncio.run(run_edit_assembly_stage(_ctx(tmp_path), _container(), backend="blender"))
    assert captured == {}


def test_presenter_model_resolved_and_passed(tmp_path: Path, captured: dict) -> None:
    (tmp_path / "stage.vrm").write_bytes(b"v")
    (tmp_path / "edit_plan.json").write_text(json.dumps(
        {"presenter": {"model": "stage.vrm"}, "beats": []}), encoding="utf-8")
    asyncio.run(run_edit_assembly_stage(_ctx(tmp_path), _container()))
    assert captured["presenter"].model == str((tmp_path / "stage.vrm").resolve())


def test_presenter_cues_resolved_and_passed(tmp_path: Path, captured: dict) -> None:
    (tmp_path / "stage.vrm").write_bytes(b"v")
    (tmp_path / "edit_plan.json").write_text(json.dumps({"presenter": {"model": "stage.vrm", "cues": [
        {"action": "clap", "at": {"scene": 2, "cue": "重點"}},
        {"expression": "smug", "at": {"seconds": 1.0}},
    ]}, "beats": []}), encoding="utf-8")
    asyncio.run(run_edit_assembly_stage(_ctx(tmp_path), _container()))
    cues = captured["presenter_cues"]
    assert [c.cue.expression or c.cue.action for c in cues] == ["smug", "clap"]
    assert 4.2 < cues[1].start < 9.8


def test_bad_presenter_cue_fails_before_rendering(tmp_path: Path, captured: dict) -> None:
    (tmp_path / "stage.vrm").write_bytes(b"v")
    (tmp_path / "edit_plan.json").write_text(json.dumps({"presenter": {"model": "stage.vrm", "cues": [
        {"action": "clap", "at": {"scene": 7}}]}, "beats": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="presenter cue 0"):
        asyncio.run(run_edit_assembly_stage(_ctx(tmp_path), _container()))
    assert captured == {}


def test_missing_presenter_model_fails_before_rendering(tmp_path: Path, captured: dict) -> None:
    (tmp_path / "edit_plan.json").write_text(json.dumps(
        {"presenter": {"model": "nope.vrm"}, "beats": []}), encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="presenter model"):
        asyncio.run(run_edit_assembly_stage(_ctx(tmp_path), _container()))
    assert captured == {}


def test_hyperframes_rejects_presenter(tmp_path: Path, captured: dict) -> None:
    (tmp_path / "stage.vrm").write_bytes(b"v")
    (tmp_path / "edit_plan.json").write_text(json.dumps(
        {"presenter": {"model": "stage.vrm"}, "beats": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="presenter"):
        asyncio.run(run_edit_assembly_stage(_ctx(tmp_path), _container(), backend="hyperframes"))
