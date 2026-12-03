"""Edit plan: which graphic beats appear where, and resolving them to seconds.

The plan lives in ``<run_dir>/edit_plan.json`` and is meant to be hand-edited.
Each beat is anchored either at absolute ``seconds`` or at a ``scene`` (its
start), optionally refined by a ``cue`` phrase spoken in that scene.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

logger = logging.getLogger(__name__)

_FROZEN = ConfigDict(frozen=True, extra="forbid")
_Text = Annotated[str, Field(min_length=1, max_length=60)]


class Anchor(BaseModel):
    """When a beat starts: absolute ``seconds``, or a ``scene`` plus optional ``cue``."""

    model_config = _FROZEN

    seconds: float | None = Field(default=None, ge=0)
    scene: int | None = Field(default=None, ge=1)
    cue: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _exactly_one_kind(self) -> Anchor:
        if (self.seconds is None) == (self.scene is None):
            raise ValueError("anchor needs exactly one of 'seconds' or 'scene'")
        if self.cue is not None and self.scene is None:
            raise ValueError("'cue' only works together with 'scene'")
        return self


class _BeatBase(BaseModel):
    model_config = _FROZEN

    at: Anchor
    duration: float = Field(default=3.0, gt=0, le=30)


class SectionTitle(_BeatBase):
    """Big gradient title over a blurred, darkened background."""

    type: Literal["section_title"] = "section_title"
    text: _Text
    duration: float = Field(default=2.5, gt=0, le=30)


class StatCard(_BeatBase):
    """White info card with a label, one big value and an optional sub line."""

    type: Literal["stat_card"] = "stat_card"
    label: _Text
    value: _Text
    sub: str = Field(default="", max_length=60)


class DuoCard(_BeatBase):
    """White card comparing two items, each ``(headline, caption)``."""

    type: Literal["duo_card"] = "duo_card"
    label: _Text
    left: tuple[_Text, _Text]
    right: tuple[_Text, _Text]


class Tag(_BeatBase):
    """Cream tilted caption tag that slides in from the left."""

    type: Literal["tag"] = "tag"
    text: _Text


class Sticker(_BeatBase):
    """Emoji with a white die-cut border that pops in and bobs."""

    type: Literal["sticker"] = "sticker"
    emoji: Annotated[str, Field(min_length=1, max_length=8)]
    duration: float = Field(default=2.0, gt=0, le=30)


Beat = Annotated[
    Union[SectionTitle, StatCard, DuoCard, Tag, Sticker],
    Field(discriminator="type"),
]


PresenterAction = Literal[
    "sway", "clap", "think", "serious_study", "point", "nod", "shrug", "facepalm", "wave", "cheer",
]
PresenterMeme = Literal["smug", "serious", "shock", "dead_eye", "wink", "cry", "pout", "sparkle", "confused"]


class PresenterCue(BaseModel):
    """A gesture and/or meme expression for the presenter, anchored like a beat."""

    model_config = _FROZEN

    action: PresenterAction | None = None
    expression: PresenterMeme | None = None
    at: Anchor
    duration: float = Field(default=2.5, ge=0.5, le=10)

    @model_validator(mode="after")
    def _something_to_do(self) -> PresenterCue:
        if self.action is None and self.expression is None:
            raise ValueError("presenter cue needs an 'action' or an 'expression'")
        return self


MODEL_KINDS = {".vrm": "vrm", ".model3.json": "live2d"}


class PresenterSpec(BaseModel):
    """Optional on-screen presenter (VRM or Live2D Cubism model), lip-synced to the voice track."""

    model_config = _FROZEN

    model: str = Field(min_length=1)
    side: Literal["right", "left"] = "right"
    height: float = Field(default=0.62, ge=0.3, le=0.9)  # share of frame height
    framing: Literal["upper", "full"] = "upper"
    cues: tuple[PresenterCue, ...] = ()

    @model_validator(mode="after")
    def _known_model(self) -> PresenterSpec:
        if not any(self.model.lower().endswith(ext) for ext in MODEL_KINDS):
            raise ValueError(f"presenter model must be a .vrm or .model3.json file, got {self.model!r}")
        return self

    @property
    def kind(self) -> Literal["vrm", "live2d"]:
        """Renderer backend picked from the model file: three-vrm or Live2D Cubism."""
        return "live2d" if self.model.lower().endswith(".model3.json") else "vrm"


class EditPlan(BaseModel):
    model_config = _FROZEN

    presenter: PresenterSpec | None = None
    beats: tuple[Beat, ...] = ()


@dataclass(frozen=True)
class ResolvedBeat:
    """A beat placed on the output timeline. ``index`` is its position in the plan."""

    index: int
    beat: Beat
    start: float
    end: float


@dataclass(frozen=True)
class ResolvedCue:
    """A presenter cue placed on the output timeline. ``index`` is its position in ``cues``."""

    index: int
    cue: PresenterCue
    start: float
    end: float


def load_plan(path: Path) -> EditPlan:
    """Read and validate an edit plan; pydantic errors name the failing beat index."""
    return EditPlan.model_validate_json(path.read_text(encoding="utf-8"))


def save_plan(plan: EditPlan, path: Path) -> None:
    """Write the plan as readable JSON, each beat's ``type`` first; keeps the presenter block."""
    dumped = plan.model_dump(mode="json", exclude_none=True)
    beats = [
        {"type": beat["type"], **{k: v for k, v in beat.items() if k != "type"}}
        for beat in dumped["beats"]
    ]
    body = {"presenter": dumped["presenter"]} if "presenter" in dumped else {}
    path.write_text(
        json.dumps({**body, "beats": beats}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def default_plan(script: Any) -> EditPlan:
    """One section title per chapter, at the chapter's first scene. Empty without chapters."""
    first_scene: dict[int, int] = {}
    for scene in script.scenes:
        chapter = getattr(scene, "chapter_number", None)
        if chapter is not None and chapter not in first_scene:
            first_scene[chapter] = scene.scene_number
    beats = tuple(
        SectionTitle(text=chapter.title[:60], at=Anchor(scene=first_scene[chapter.chapter_number]))
        for chapter in getattr(script, "chapters", ())
        if chapter.chapter_number in first_scene and chapter.title.strip()
    )
    return EditPlan(beats=beats)


def scene_timing(segments: Sequence[Any]) -> tuple[dict[int, float], dict[int, float]]:
    """Scene start and duration on the full audio track.

    ``full.mp3`` is a gapless concat of per-scene audio in scene order, so a
    scene starts at the summed durations of the scenes before it.
    """
    starts: dict[int, float] = {}
    durations: dict[int, float] = {}
    cursor = 0.0
    for segment in sorted(segments, key=lambda s: s.scene_number):
        starts[segment.scene_number] = cursor
        durations[segment.scene_number] = segment.duration_seconds
        cursor += segment.duration_seconds
    return starts, durations


def resolve_beats(
    plan: EditPlan,
    *,
    scene_starts: Mapping[int, float],
    scene_durations: Mapping[int, float],
    narrations: Mapping[int, str],
    srt_entries: Sequence[tuple[float, float, str]],
    total: float,
) -> tuple[ResolvedBeat, ...]:
    """Place every beat in seconds, sorted by start. Raises ValueError naming the beat."""
    resolved = []
    for index, beat in enumerate(plan.beats):
        start = _anchor_time(
            f"beat {index}", beat.at, scene_starts, scene_durations, narrations, srt_entries,
        )
        if start >= total:
            raise ValueError(
                f"beat {index} ({beat.type}) starts at {start:.2f}s, "
                f"past the end of the audio ({total:.2f}s)"
            )
        resolved.append(ResolvedBeat(index, beat, start, min(start + beat.duration, total)))
    return tuple(sorted(resolved, key=lambda r: r.start))


def resolve_cues(
    plan: EditPlan,
    *,
    scene_starts: Mapping[int, float],
    scene_durations: Mapping[int, float],
    narrations: Mapping[int, str],
    srt_entries: Sequence[tuple[float, float, str]],
    total: float,
) -> tuple[ResolvedCue, ...]:
    """Place every presenter cue in seconds, sorted by start. Raises ValueError naming the cue."""
    cues = plan.presenter.cues if plan.presenter else ()
    resolved = []
    for index, cue in enumerate(cues):
        label = f"presenter cue {index}"
        start = _anchor_time(label, cue.at, scene_starts, scene_durations, narrations, srt_entries)
        if start >= total:
            raise ValueError(f"{label} starts at {start:.2f}s, past the end of the audio ({total:.2f}s)")
        resolved.append(ResolvedCue(index, cue, start, min(start + cue.duration, total)))
    return tuple(sorted(resolved, key=lambda r: r.start))


def _anchor_time(
    label: str,
    at: Anchor,
    scene_starts: Mapping[int, float],
    scene_durations: Mapping[int, float],
    narrations: Mapping[int, str],
    srt_entries: Sequence[tuple[float, float, str]],
) -> float:
    if at.seconds is not None:
        return at.seconds
    scene = at.scene
    if scene not in scene_starts:
        raise ValueError(f"{label}: scene {scene} is not in the voice track")
    start, duration = scene_starts[scene], scene_durations[scene]
    if at.cue is None:
        return start
    hit = _cue_in_subtitles(at.cue, start, start + duration, srt_entries)
    if hit is not None:
        return hit
    narration = narrations.get(scene, "")
    pos = narration.find(at.cue)
    if pos < 0:
        raise ValueError(f"{label}: cue {at.cue!r} not found in scene {scene}")
    logger.warning(
        "%s: cue %r not in subtitles of scene %d; estimating from narration",
        label, at.cue, scene,
    )
    return start + duration * pos / max(1, len(narration))


def _cue_in_subtitles(
    cue: str,
    scene_start: float,
    scene_end: float,
    srt_entries: Sequence[tuple[float, float, str]],
) -> float | None:
    """Start time of ``cue`` inside the first subtitle entry of the scene that contains it."""
    for start, end, text in srt_entries:
        if not scene_start - 0.05 <= start < scene_end:
            continue
        flat = text.replace("\n", "")
        pos = flat.find(cue)
        if pos >= 0:
            return start + (end - start) * pos / max(1, len(flat))
    return None
