"""Real presenter render: headless Chromium + three-vrm. Skipped unless the toolchain and model exist."""

from __future__ import annotations

import importlib.util
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from content_farm.assembly.edit.presenter import PresenterTracks, build_tracks
from content_farm.assembly.edit.presenter_render import WEB_FILES, render_presenter_frames, stage_web_dir

MODEL = Path("output/20261117_editing_replica_demo/presenter/stage.vrm")


def test_stage_web_dir_copies_page_and_links_modules(tmp_path: Path) -> None:
    model = tmp_path / "m.vrm"
    model.write_bytes(b"vrm")
    modules = tmp_path / "mods"
    modules.mkdir()
    stage = stage_web_dir(tmp_path / "work", model, modules)
    assert all((stage / name).is_file() for name in WEB_FILES)
    assert (stage / "model.vrm").read_bytes() == b"vrm"
    assert (stage / "node_modules").resolve() == modules.resolve()
    stage_web_dir(tmp_path / "work", model, modules)  # re-staging replaces the link


needs_browser = pytest.mark.skipif(
    importlib.util.find_spec("playwright") is None or shutil.which("npm") is None or not MODEL.is_file(),
    reason="needs playwright, npm and the stage.vrm model",
)


@needs_browser
def test_renders_transparent_frames(tmp_path: Path) -> None:
    tracks = build_tracks(np.zeros(48000, np.float32), (), 10, 30)
    out = render_presenter_frames(model=MODEL, work_dir=tmp_path, tracks=tracks, size=256,
                                  framing="upper", fps=30)
    frames = sorted(out.glob("p_*.png"))
    assert len(frames) == 10
    img = np.asarray(Image.open(frames[0]))
    assert img.shape == (256, 256, 4)
    assert img[..., 3].max() == 255 and img[0, 0, 3] == 0


@needs_browser
def test_gestures_and_memes_change_the_frame_and_head_is_in_frame(tmp_path: Path) -> None:
    n = 3
    tracks = PresenterTracks(
        mouth=(0.0,) * n, vowel=(0,) * n, blink=(0.0,) * n, expr=(None,) * n, expr_weight=(0.0,) * n,
        action=(None, "serious_study", None), action_weight=(0.0, 1.0, 0.0), action_phase=(0.0, 0.5, 0.0),
        meme=(None, None, "shock"), meme_weight=(0.0, 0.0, 1.0),
    )
    out = render_presenter_frames(model=MODEL, work_dir=tmp_path, tracks=tracks, size=256,
                                  framing="upper", fps=30)
    idle, gesture, meme = (np.asarray(Image.open(p)).astype(int) for p in sorted(out.glob("p_*.png")))
    assert idle[: int(256 * 0.03), :, 3].max() == 0  # headroom: hair top not clipped
    assert np.abs(gesture - idle).mean() > 1.0
    assert np.abs(meme - idle).mean() > 0.2


LIVE2D_MODEL = Path(os.environ.get("CF_LIVE2D_TEST_MODEL", "/nonexistent.model3.json"))
needs_live2d = pytest.mark.skipif(
    importlib.util.find_spec("playwright") is None or shutil.which("npm") is None
    or not os.environ.get("CF_LIVE2D_CORE") or not LIVE2D_MODEL.is_file(),
    reason="needs playwright, npm, CF_LIVE2D_CORE and CF_LIVE2D_TEST_MODEL",
)


@needs_live2d
def test_live2d_gestures_and_memes_change_the_frame(tmp_path: Path) -> None:
    n = 3
    tracks = PresenterTracks(
        mouth=(0.0, 0.8, 0.0), vowel=(0,) * n, blink=(0.0,) * n, expr=(None,) * n, expr_weight=(0.0,) * n,
        action=(None, "serious_study", None), action_weight=(0.0, 1.0, 0.0), action_phase=(0.0, 0.5, 0.0),
        meme=(None, None, "cry"), meme_weight=(0.0, 0.0, 1.0),
    )
    out = render_presenter_frames(model=LIVE2D_MODEL, work_dir=tmp_path, tracks=tracks, size=256,
                                  framing="upper", fps=30, kind="live2d")
    idle, gesture, meme = (np.asarray(Image.open(p)).astype(int) for p in sorted(out.glob("p_*.png")))
    assert idle.shape == (256, 256, 4) and idle[..., 3].max() == 255 and idle[0, 0, 3] == 0
    assert idle[: int(256 * 0.01), :, 3].max() == 0  # headroom
    assert np.abs(gesture - idle).mean() > 0.3
    assert np.abs(meme - idle).mean() > 0.2
