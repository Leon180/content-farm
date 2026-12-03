"""Presenter layer, I/O: render the VRM or Live2D character to a transparent PNG sequence.

A local copy of ``presenter_web`` (three.js + three-vrm) plus the model is
served from a localhost thread server and driven frame by frame in headless
Chromium. Node packages are installed once (``npm ci`` against the pinned
lockfile) into a per-user cache and symlinked into the work dir.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import logging
import os
import shutil
import socketserver
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from content_farm.assembly.edit.presenter import PresenterTracks

logger = logging.getLogger(__name__)

WEB_SRC = Path(__file__).with_name("presenter_web")
WEB_FILES = ("index.html", "scene.js", "look.js", "detail.js", "gestures.js", "memes.js", "symbols.js")
LOCK_FILES = ("package.json", "package-lock.json")
CHROMIUM_ARGS = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"]
LOAD_TIMEOUT_MS = 60_000


def cache_root() -> Path:
    base = os.environ.get("CF_PRESENTER_CACHE") or Path.home() / ".cache" / "content-farm"
    return Path(base) / "presenter_web"


def ensure_node_modules(root: Path | None = None) -> Path:
    """Install the pinned three.js packages once; returns the ``node_modules`` directory."""
    digest = hashlib.sha256(b"".join((WEB_SRC / f).read_bytes() for f in LOCK_FILES)).hexdigest()[:12]
    target = (root or cache_root()) / digest
    modules = target / "node_modules"
    if (modules / "three").is_dir() and (modules / "@pixiv" / "three-vrm").is_dir():
        return modules
    npm = shutil.which("npm")
    if npm is None:
        raise FileNotFoundError("npm not found: the presenter layer needs Node.js (brew install node)")
    target.mkdir(parents=True, exist_ok=True)
    for name in LOCK_FILES:
        shutil.copy2(WEB_SRC / name, target / name)
    logger.info("presenter: installing three.js packages into %s", target)
    result = subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=target, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"npm ci failed for the presenter runtime: {result.stderr[-500:]}")
    return modules


def stage_web_dir(work_dir: Path, model: Path, node_modules: Path) -> Path:
    """Copy the page and model into ``work_dir/presenter_web`` and link the node packages."""
    stage = work_dir / "presenter_web"
    stage.mkdir(parents=True, exist_ok=True)
    for name in WEB_FILES:
        shutil.copy2(WEB_SRC / name, stage / name)
    shutil.copy2(model, stage / "model.vrm")
    link = stage / "node_modules"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(node_modules, target_is_directory=True)
    return stage


@contextmanager
def serve(directory: Path) -> Iterator[int]:
    """Serve ``directory`` on a free localhost port for the duration of the block."""
    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    handler.log_message = lambda *args: None
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()


def _frame_args(tracks: PresenterTracks, i: int, fps: int) -> dict:
    return {
        "t": i / fps, "mouth": tracks.mouth[i], "vowel": tracks.vowel[i], "blink": tracks.blink[i],
        "expr": tracks.expr[i], "exprWeight": tracks.expr_weight[i],
        "action": _at(tracks.action, i), "actionWeight": _at(tracks.action_weight, i, 0.0),
        "actionPhase": _at(tracks.action_phase, i, 0.0),
        "meme": _at(tracks.meme, i), "memeWeight": _at(tracks.meme_weight, i, 0.0),
    }


def _at(track: tuple, i: int, default=None):
    return track[i] if i < len(track) else default


def _prepare(kind: str, work_dir: Path, model: Path) -> tuple[Path, str]:
    """Stage the page for ``kind``; returns the stage dir and the page path with its own query."""
    if kind == "live2d":
        from content_farm.assembly.edit import presenter_live2d_render

        return presenter_live2d_render.prepare(work_dir, model, cache_root().parent)
    return stage_web_dir(work_dir, model, ensure_node_modules()), "index.html?"


def _frame_args_for(kind: str, page, tracks: PresenterTracks, fps: int, side: str) -> Callable[[int], dict]:
    if kind == "live2d":
        from content_farm.assembly.edit import presenter_live2d_render

        ids = frozenset(page.evaluate("window.paramIds"))
        return presenter_live2d_render.frame_args_factory(ids, tracks, fps, side)
    return partial(_frame_args, tracks, fps=fps)


def render_presenter_frames(
    *, model: Path, work_dir: Path, tracks: PresenterTracks, size: int, framing: str, fps: int,
    side: str = "right", kind: str = "vrm",
) -> Path:
    """Render one PNG per track frame into ``work_dir/presenter_frames``; returns that dir.

    ``kind`` picks the page: ``vrm`` (three-vrm) or ``live2d`` (Cubism Web Framework).
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("the presenter layer needs Playwright: pip install -e '.[browser]'") from exc
    stage, page_path = _prepare(kind, work_dir, model)
    out_dir = work_dir / "presenter_frames"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    with serve(stage) as port, sync_playwright() as pw:
        browser = pw.chromium.launch(args=CHROMIUM_ARGS)
        try:
            page = browser.new_page(viewport={"width": size, "height": size})
            sep = "" if page_path.endswith("?") else "&"
            page.goto(f"http://127.0.0.1:{port}/{page_path}{sep}size={size}&framing={framing}&side={side}")
            page.wait_for_function("window.ready || window.loadError", timeout=LOAD_TIMEOUT_MS)
            error = page.evaluate("window.loadError")
            if error:
                raise RuntimeError(f"presenter model failed to load: {error}")
            frame_args = _frame_args_for(kind, page, tracks, fps, side)
            for i in range(len(tracks.mouth)):
                url = page.evaluate("a => window.renderFrame(a)", frame_args(i))
                (out_dir / f"p_{i:05d}.png").write_bytes(base64.b64decode(url.split(",", 1)[1]))
                if i and i % (fps * 30) == 0:
                    logger.info("presenter: %d / %d frames", i, len(tracks.mouth))
        finally:
            browser.close()
    return out_dir
