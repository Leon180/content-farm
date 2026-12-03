"""Live2D presenter, I/O: build the Cubism web runtime once and stage a model for rendering.

The page (``presenter_live2d_web/stage.ts``) is bundled with the official Cubism
Web Framework (Live2D Open Software License, cloned at a pinned tag) by esbuild
into a per-user cache. Cubism Core is proprietary and never fetched by this
code: the user downloads it and points ``CF_LIVE2D_CORE`` at it.

Frame protocol (shared with the VRM page): ``window.ready`` / ``window.loadError``
after load, ``window.paramIds`` lists the model's parameters, and
``window.renderFrame({t, params, meme, memeWeight})`` returns a PNG data URL.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from content_farm.assembly.edit.presenter import PresenterTracks
from content_farm.assembly.edit.presenter_live2d import (
    core_path,
    filter_params,
    frame_params,
    missing_contract_params,
    model_files,
)

logger = logging.getLogger(__name__)

WEB_SRC = Path(__file__).with_name("presenter_live2d_web")
SHARED_SYMBOLS = Path(__file__).with_name("presenter_web") / "symbols.js"
PAGE_FILES = ("index.html",)
BUILD_INPUTS = ("stage.ts", "package.json")
FRAMEWORK_REPO = "https://github.com/Live2D/CubismWebFramework.git"
FRAMEWORK_TAG = "5-r.5"
BUNDLE = "stage.bundle.js"


def _run(cmd: list[str], cwd: Path, what: str) -> None:
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"{what} failed: {result.stderr[-500:]}")


def _tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise FileNotFoundError(f"{name} not found: the Live2D presenter needs it to build its runtime")
    return path


def ensure_bundle(cache: Path) -> Path:
    """Clone the framework, install esbuild and bundle ``stage.ts`` once per input digest."""
    digest = hashlib.sha256(
        FRAMEWORK_TAG.encode() + b"".join((WEB_SRC / f).read_bytes() for f in BUILD_INPUTS),
    ).hexdigest()[:12]
    target = cache / "presenter_live2d" / digest
    bundle = target / BUNDLE
    if bundle.is_file():
        return bundle
    target.mkdir(parents=True, exist_ok=True)
    for name in BUILD_INPUTS:
        shutil.copy2(WEB_SRC / name, target / name)
    if not (target / "Framework").is_dir():
        logger.info("presenter: cloning Cubism Web Framework %s", FRAMEWORK_TAG)
        _run([_tool("git"), "clone", "--depth", "1", "--branch", FRAMEWORK_TAG, FRAMEWORK_REPO, "Framework"],
             target, "cloning the Cubism Web Framework")
    if not (target / "node_modules" / "esbuild").is_dir():
        _run([_tool("npm"), "install", "--no-audit", "--no-fund"], target, "npm install for the Live2D runtime")
    _run([str(target / "node_modules" / ".bin" / "esbuild"), "stage.ts", "--bundle", "--format=esm",
          f"--outfile={BUNDLE}", "--alias:@framework=./Framework/src", "--external:./symbols.js", "--log-level=warning"],
         target, "bundling the Live2D page")
    return bundle


def stage_dir(work_dir: Path, model3: Path, bundle: Path, core: Path) -> Path:
    """Copy page, bundle, shared symbols, Cubism Core and the model folder into ``work_dir``."""
    stage = work_dir / "presenter_live2d"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    for name in PAGE_FILES:
        shutil.copy2(WEB_SRC / name, stage / name)
    shutil.copy2(SHARED_SYMBOLS, stage / "symbols.js")
    shutil.copy2(bundle, stage / BUNDLE)
    shutil.copy2(core, stage / "live2dcubismcore.min.js")
    shaders = bundle.parent / "Framework" / "Shaders" / "WebGL"
    if shaders.is_dir():
        shutil.copytree(shaders, stage / "shaders")
    for rel in model_files(model3):
        dest = stage / "model" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(model3.parent / rel, dest)
    return stage


def prepare(work_dir: Path, model3: Path, cache: Path) -> tuple[Path, str]:
    """Stage everything; returns the stage dir and the page path (with the model file name)."""
    core = core_path()  # fail before any build work if Core is missing
    stage = stage_dir(work_dir, model3, ensure_bundle(cache), core)
    return stage, f"index.html?model=model/{model3.name}"


def frame_args_factory(
    ids: frozenset[str], tracks: PresenterTracks, fps: int, side: str,
) -> Callable[[int], dict]:
    """Per-frame page arguments, restricted to the parameters the loaded model has."""
    missing = missing_contract_params(ids)
    if missing:
        logger.warning("presenter: Live2D model lacks %d contract parameters: %s", len(missing), ", ".join(missing))

    def frame_args(i: int) -> dict:
        return {
            "t": i / fps,
            "params": filter_params(frame_params(tracks, i, fps, side), ids),
            "meme": tracks.meme[i] if i < len(tracks.meme) else None,
            "memeWeight": tracks.meme_weight[i] if i < len(tracks.meme_weight) else 0.0,
        }

    return frame_args
