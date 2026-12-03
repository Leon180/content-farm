"""Tests for the HyperFrames edit backend: generated markup and the render runner."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from content_farm.assembly.edit import hf_render
from content_farm.assembly.edit.hf_markup import Canvas, captions_html, index_html, overlays_html
from content_farm.assembly.edit.layers import ClipBound, build_layers
from content_farm.assembly.edit.plan import (
    Anchor,
    DuoCard,
    ResolvedBeat,
    SectionTitle,
    StatCard,
    Sticker,
    Tag,
)

LANDSCAPE = Canvas(width=1920, height=1080, fps=30, total=12.0)
PORTRAIT = Canvas(width=1080, height=1920, fps=30, total=12.0)
AT = Anchor(seconds=0.0)


def _beats() -> list[ResolvedBeat]:
    plan = [
        SectionTitle(text="開場", at=AT),
        StatCard(label="密度", value="1 間", sub="第一", at=AT),
        DuoCard(label="比較", left=("台灣", "多"), right=("新加坡", "少"), at=AT),
        Tag(text="<b>1980</b> & co", at=AT),
        Sticker(emoji="⏰", at=AT),
    ]
    starts = (0.0, 2.0, 5.0, 8.0, 10.0)
    return [
        ResolvedBeat(index=i, beat=b, start=s, end=min(12.0, s + b.duration))
        for i, (b, s) in enumerate(zip(plan, starts, strict=True))
    ]


def _attr(markup: str, element_id: str, name: str) -> str:
    match = re.search(rf'id="{element_id}"[^>]*?{name}="([^"]*)"', markup)
    assert match, f"{element_id} has no {name}"
    return match.group(1)


# -- index ------------------------------------------------------------------

def test_index_has_base_video_audio_and_hosts() -> None:
    html = index_html(LANDSCAPE, (ClipBound(0.0, 5.0), ClipBound(5.0, 12.0)))
    assert 'data-composition-id="main"' in html
    assert _attr(html, "root", "data-duration") == "12.000"
    assert _attr(html, "base", "data-duration") == "12.000"
    assert "muted" in re.search(r'<video id="base"[^>]*>', html).group(0)
    assert _attr(html, "voice", "src") == "assets/mix.wav"
    assert 'data-composition-src="compositions/overlays.html"' in html
    assert 'data-composition-src="compositions/captions.html"' in html
    assert 'window.__timelines["main"]' in html


def test_index_pushes_in_once_per_clip() -> None:
    html = index_html(LANDSCAPE, (ClipBound(0.0, 5.0), ClipBound(5.0, 12.0)))
    tweens = re.findall(r'tl\.fromTo\("#push".*?duration: ([\d.]+).*?\}, ([\d.]+)\);', html)
    assert tweens == [("5.000", "0.000"), ("7.000", "5.000")]


def test_index_fades_out_at_end() -> None:
    html = index_html(LANDSCAPE, (ClipBound(0.0, 12.0),))
    assert _attr(html, "fadeout", "data-start") == "11.500"


def test_index_rejects_empty_bounds() -> None:
    with pytest.raises(ValueError, match="clip"):
        index_html(LANDSCAPE, ())


# -- overlays ---------------------------------------------------------------

def test_overlays_one_clip_per_beat_with_layer_timing() -> None:
    beats = _beats()
    layers = build_layers(beats, LANDSCAPE.total)
    html = overlays_html(LANDSCAPE, beats, layers)
    for ov in layers.overlays:
        el = f"ov-b{ov.asset}"
        assert float(_attr(html, el, "data-start")) == pytest.approx(ov.start)
        assert float(_attr(html, el, "data-duration")) == pytest.approx(ov.end - ov.start)
    assert 'window.__timelines["overlays"]' in html


def test_overlays_place_at_layer_centres() -> None:
    beats = _beats()
    layers = build_layers(beats, LANDSCAPE.total)
    html = overlays_html(LANDSCAPE, beats, layers)
    tag = next(o for o in layers.overlays if o.asset == 3)
    style = _attr(html, "ov-b3", "style")
    assert f"left:{tag.cx * 1920:.0f}px" in style
    assert f"top:{tag.cy * 1080:.0f}px" in style


def test_overlays_windows_match_layers() -> None:
    beats = _beats()
    layers = build_layers(beats, LANDSCAPE.total)
    html = overlays_html(LANDSCAPE, beats, layers)
    kinds = re.findall(r'class="clip win (\w+)"', html)
    assert kinds == [w.kind for w in layers.windows]
    assert "title_bg" in kinds and "blur_in" in kinds


def test_overlays_escape_text() -> None:
    beats = _beats()
    html = overlays_html(LANDSCAPE, beats, build_layers(beats, LANDSCAPE.total))
    assert "<b>1980</b>" not in html
    assert "&lt;b&gt;1980&lt;/b&gt; &amp; co" in html


def test_overlays_scale_with_canvas() -> None:
    beats = _beats()
    big = Canvas(width=3840, height=2160, fps=30, total=12.0)
    html = overlays_html(big, beats, build_layers(beats, big.total))
    assert "font-size: 208px" in html  # title 104px at 1080p, doubled
    assert "font-size: 172px" in html  # card value 86px at 1080p, doubled


# -- captions ---------------------------------------------------------------

def test_captions_timed_and_escaped() -> None:
    html = captions_html(LANDSCAPE, [(0.38, 3.26, "台灣，\n<13>家"), (3.6, 6.4, "第二句")])
    assert _attr(html, "cap0", "data-start") == "0.380"
    assert _attr(html, "cap0", "data-duration") == "2.880"
    assert "台灣，<br>&lt;13&gt;家" in html
    assert 'window.__timelines["captions"]' in html


def test_captions_bottom_in_landscape_centre_in_portrait() -> None:
    assert "bottom: 80px" in captions_html(LANDSCAPE, [(0.0, 1.0, "a")])
    assert "top: 50%" in captions_html(PORTRAIT, [(0.0, 1.0, "a")])


def test_captions_empty_is_still_a_valid_scene() -> None:
    html = captions_html(LANDSCAPE, [])
    assert 'window.__timelines["captions"]' in html


# -- render runner ----------------------------------------------------------

def test_render_project_invokes_pinned_cli_without_telemetry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict = {}
    out = tmp_path / "out.mp4"

    def fake_run(cmd, **kwargs):
        seen.update(cmd=cmd, env=kwargs["env"])
        out.write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    monkeypatch.setattr(hf_render.shutil, "which", lambda _: "/usr/bin/npx")
    monkeypatch.setattr(hf_render.subprocess, "run", fake_run)
    hf_render.render_project(tmp_path, out)

    assert seen["cmd"][:4] == ["/usr/bin/npx", "--yes", f"hyperframes@{hf_render.HYPERFRAMES_VERSION}", "render"]
    assert str(tmp_path) in seen["cmd"] and str(out) in seen["cmd"]
    assert seen["env"]["HYPERFRAMES_NO_TELEMETRY"] == "1"
    assert seen["env"]["DO_NOT_TRACK"] == "1"


def test_render_project_reports_cli_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hf_render.shutil, "which", lambda _: "/usr/bin/npx")
    monkeypatch.setattr(
        hf_render.subprocess, "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "lint error: bad clip"),
    )
    with pytest.raises(RuntimeError, match="bad clip"):
        hf_render.render_project(tmp_path, tmp_path / "out.mp4")


def test_render_project_requires_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hf_render.shutil, "which", lambda _: "/usr/bin/npx")
    monkeypatch.setattr(
        hf_render.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    with pytest.raises(RuntimeError, match="no output"):
        hf_render.render_project(tmp_path, tmp_path / "out.mp4")


def test_render_project_needs_npx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hf_render.shutil, "which", lambda _: None)
    with pytest.raises(FileNotFoundError, match="npx"):
        hf_render.render_project(tmp_path, tmp_path / "out.mp4")


def test_long_title_shrinks_to_fit_width() -> None:
    beat = ResolvedBeat(index=0, beat=SectionTitle(text="同樣五根，怎麼一次多一次少", at=AT), start=0.0, end=2.5)
    html = overlays_html(PORTRAIT, [beat], build_layers([beat], PORTRAIT.total))
    size = int(re.search(r'<span style="font-size: (\d+)px">', html).group(1))
    assert size * 13 <= 0.9 * 1080
    short = ResolvedBeat(index=0, beat=SectionTitle(text="開場", at=AT), start=0.0, end=2.5)
    html = overlays_html(PORTRAIT, [short], build_layers([short], PORTRAIT.total))
    assert '<span style="font-size: 104px">' in html
