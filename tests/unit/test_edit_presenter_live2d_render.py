"""Live2D presenter I/O: staging, frame arguments and backend dispatch (no browser needed)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from content_farm.assembly.edit import presenter_live2d_render as l2r
from content_farm.assembly.edit import presenter_render
from content_farm.assembly.edit.presenter import PresenterTracks
from content_farm.assembly.edit.presenter_live2d import RIG_PARAMS


def _model(folder: Path) -> Path:
    (folder / "tex").mkdir(parents=True)
    (folder / "hero.moc3").write_bytes(b"moc")
    (folder / "tex" / "t0.png").write_bytes(b"png")
    model3 = folder / "hero.model3.json"
    model3.write_text(json.dumps({"Version": 3, "FileReferences": {"Moc": "hero.moc3", "Textures": ["tex/t0.png"]}}))
    return model3


def _tracks(n: int = 2) -> PresenterTracks:
    return PresenterTracks(mouth=(0.5,) * n, vowel=(0,) * n, blink=(0.0,) * n, expr=(None,) * n,
                           expr_weight=(0.0,) * n, meme=("cry",) * n, meme_weight=(1.0,) * n)


def test_stage_dir_copies_page_runtime_core_and_model(tmp_path: Path) -> None:
    model3 = _model(tmp_path / "src")
    bundle = tmp_path / "b.js"
    bundle.write_text("//bundle")
    (tmp_path / "Framework" / "Shaders" / "WebGL").mkdir(parents=True)
    (tmp_path / "Framework" / "Shaders" / "WebGL" / "copy.frag").write_text("//frag")
    core = tmp_path / "core.js"
    core.write_text("//core")
    stage = l2r.stage_dir(tmp_path / "work", model3, bundle, core)
    for name in ("index.html", "symbols.js", l2r.BUNDLE, "live2dcubismcore.min.js",
                 "model/hero.model3.json", "model/hero.moc3", "model/tex/t0.png", "shaders/copy.frag"):
        assert (stage / name).is_file(), name
    l2r.stage_dir(tmp_path / "work", model3, bundle, core)  # re-staging starts clean


def test_prepare_fails_before_building_when_core_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CF_LIVE2D_CORE", raising=False)
    monkeypatch.setattr(l2r, "ensure_bundle", lambda cache: pytest.fail("must not build"))
    with pytest.raises(FileNotFoundError, match="CF_LIVE2D_CORE"):
        l2r.prepare(tmp_path, _model(tmp_path / "m"), tmp_path / "cache")


def test_prepare_returns_page_with_model_query(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core = tmp_path / "live2dcubismcore.min.js"
    core.write_text("//core")
    bundle = tmp_path / "b.js"
    bundle.write_text("//b")
    monkeypatch.setenv("CF_LIVE2D_CORE", str(core))
    monkeypatch.setattr(l2r, "ensure_bundle", lambda cache: bundle)
    stage, page = l2r.prepare(tmp_path / "work", _model(tmp_path / "m"), tmp_path / "cache")
    assert page == "index.html?model=model/hero.model3.json"
    assert (stage / l2r.BUNDLE).read_text() == "//b"


def test_ensure_bundle_reuses_an_existing_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(l2r, "_run", lambda cmd, cwd, what: calls.append(cmd) or (cwd / l2r.BUNDLE).write_text("x"))
    monkeypatch.setattr(l2r, "_tool", lambda name: name)
    first = l2r.ensure_bundle(tmp_path)
    assert [c[0] for c in calls] == ["git", "npm", str(first.parent / "node_modules" / ".bin" / "esbuild")]
    assert "--alias:@framework=./Framework/src" in calls[-1]
    calls.clear()
    assert l2r.ensure_bundle(tmp_path) == first and calls == []


def test_tool_and_run_report_failures(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="definitely-not-a-tool"):
        l2r._tool("definitely-not-a-tool")
    with pytest.raises(RuntimeError, match="testing failed"):
        l2r._run(["false"], tmp_path, "testing")


def test_frame_args_keep_model_params_and_warn_once(caplog: pytest.LogCaptureFixture) -> None:
    ids = frozenset({"ParamMouthOpenY", "ParamEyeLOpen"})
    with caplog.at_level(logging.WARNING):
        args = l2r.frame_args_factory(ids, _tracks(), 30, "right")
    assert "lacks" in caplog.text and "ParamArmL" in caplog.text
    first = args(0)
    assert set(first["params"]) == ids
    assert first["meme"] == "cry" and first["memeWeight"] == 1.0 and first["t"] == 0.0


def test_frame_args_with_full_rig_do_not_warn(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        args = l2r.frame_args_factory(frozenset(RIG_PARAMS), _tracks(1), 30, "left")
    assert caplog.text == ""
    plain = PresenterTracks(mouth=(0.0,), vowel=(0,), blink=(0.0,), expr=(None,), expr_weight=(0.0,))
    assert l2r.frame_args_factory(frozenset(RIG_PARAMS), plain, 30, "left")(0)["meme"] is None
    assert set(args(0)["params"]) == set(RIG_PARAMS)


def test_render_dispatches_live2d_staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = {}
    monkeypatch.setattr(l2r, "prepare", lambda work, model, cache: seen.update(model=model) or (work, "p?x=1"))
    assert presenter_render._prepare("live2d", tmp_path, tmp_path / "m.model3.json") == (tmp_path, "p?x=1")
    assert seen["model"] == tmp_path / "m.model3.json"


def test_live2d_frame_args_read_param_ids_from_the_page() -> None:
    class Page:
        def evaluate(self, expr: str):
            assert expr == "window.paramIds"
            return ["ParamMouthOpenY"]

    args = presenter_render._frame_args_for("live2d", Page(), _tracks(), 30, "right")
    assert set(args(0)["params"]) == {"ParamMouthOpenY"}
    vrm_args = presenter_render._frame_args_for("vrm", None, _tracks(), 30, "right")
    assert vrm_args(1)["mouth"] == 0.5 and "params" not in vrm_args(1)
