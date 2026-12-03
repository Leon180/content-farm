"""HTML for the HyperFrames edit backend: root composition, overlay scene, caption scene.

Timing and placement come from the same ``Layers`` the native renderer uses, so
both backends put every beat at the same time and position. Sizes are designed
at 1080 px on the short side and scale with the canvas.
"""

from __future__ import annotations

import html
from collections.abc import Sequence
from dataclasses import dataclass

from content_farm.assembly.edit.layers import ClipBound, Layers, Overlay
from content_farm.assembly.edit.plan import ResolvedBeat

GSAP_URL = "https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"
FONT_FAMILY = "EditCJK"
FONT_FILES = {900: "assets/fonts/display-black.otf", 700: "assets/fonts/display-bold.otf"}
PUSH_IN = 1.06
FADE_OUT_S = 0.5
OVERLAY_EXIT_S = 0.12
WINDOW_RAMP_S = 0.15


@dataclass(frozen=True)
class Canvas:
    width: int
    height: int
    fps: int
    total: float

    @property
    def portrait(self) -> bool:
        return self.height > self.width

    def px(self, size_at_1080: float) -> str:
        return f"{round(size_at_1080 * min(self.width, self.height) / 1080)}px"


def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def _font_faces() -> str:
    return "\n".join(
        f"@font-face {{ font-family: '{FONT_FAMILY}'; font-weight: {w}; src: url('{src}'); }}"
        for w, src in FONT_FILES.items()
    )


def _scene(comp_id: str, canvas: Canvas, css: str, body: Sequence[str], tweens: Sequence[str]) -> str:
    return f"""<template>
<style>
{_font_faces()}
#root {{ position: absolute; inset: 0; font-family: '{FONT_FAMILY}', sans-serif; }}
{css}
</style>
<div id="root" data-composition-id="{comp_id}" data-width="{canvas.width}" data-height="{canvas.height}">
{chr(10).join(body)}
</div>
<script>
const tl = gsap.timeline({{ paused: true }});
{chr(10).join(tweens)}
window.__timelines["{comp_id}"] = tl;
</script>
</template>
"""


# -- root -------------------------------------------------------------------

def _host(comp_id: str, canvas: Canvas, track: int, kind: str, z: int) -> str:
    return (
        f'<div id="{comp_id}" data-composition-id="{comp_id}" data-composition-src="compositions/{comp_id}.html" '
        f'data-start="0" data-duration="{canvas.total:.3f}" data-track-index="{track}" data-track-kind="{kind}" '
        f'data-width="{canvas.width}" data-height="{canvas.height}" style="z-index:{z}"></div>'
    )


def index_html(canvas: Canvas, bounds: Sequence[ClipBound]) -> str:
    """Root composition: base video with a push-in per clip, overlay and caption scenes, voice mix."""
    if not bounds:
        raise ValueError("index_html needs at least one clip bound")
    w, h, total = canvas.width, canvas.height, canvas.total
    tweens = [
        f'tl.fromTo("#push", {{scale: 1}}, {{scale: {PUSH_IN}, duration: {b.end - b.start:.3f}, ease: "none"}}, {b.start:.3f});'
        for b in bounds
    ]
    fade_at = max(0.0, total - FADE_OUT_S)
    tweens.append(f'tl.fromTo("#fadeout", {{opacity: 0}}, {{opacity: 1, duration: {FADE_OUT_S - 0.02}, ease: "none"}}, {fade_at:.3f});')
    return f"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width={w}, height={h}" />
<script src="{GSAP_URL}"></script>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html, body {{ width: {w}px; height: {h}px; overflow: hidden; background: #000; }}
#root {{ position: relative; width: 100%; height: 100%; overflow: hidden; }}
#push {{ position: absolute; inset: 0; z-index: 1; }}
#base {{ position: absolute; left: 0; top: 0; width: {w}px; height: {h}px; object-fit: cover; }}
#fadeout {{ position: absolute; inset: 0; background: #000; z-index: 90; }}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{total:.3f}" data-width="{w}" data-height="{h}">
<div id="push"><video id="base" class="clip" src="assets/base.mp4" muted playsinline data-start="0" data-duration="{total:.3f}" data-track-index="0"></video></div>
{_host("overlays", canvas, 1, "graphics", 50)}
{_host("captions", canvas, 2, "captions", 60)}
<div id="fadeout" class="clip" data-start="{fade_at:.3f}" data-duration="{FADE_OUT_S:.3f}" data-track-index="3"></div>
<audio id="voice" class="clip" src="assets/mix.wav" data-start="0" data-duration="{total:.3f}" data-track-index="4" data-volume="1"></audio>
</div>
<script>
const tl = gsap.timeline({{ paused: true }});
{chr(10).join(tweens)}
window.__timelines["main"] = tl;
</script>
</body>
</html>
"""


# -- overlays ---------------------------------------------------------------

def _text_em(text: str) -> float:
    """Approximate rendered width in em: full-width (CJK) glyphs 1, others 0.6."""
    return sum(1.0 if ord(ch) > 0x2E80 else 0.6 for ch in text)


def _title_px(text: str, canvas: Canvas) -> int:
    base = int(canvas.px(104)[:-2])
    fit = int(0.9 * canvas.width / max(1.0, _text_em(text)))
    return min(base, fit)


def _beat_inner(rb: ResolvedBeat, canvas: Canvas) -> str:
    beat = rb.beat
    if beat.type == "section_title":
        size = _title_px(beat.text, canvas)
        return f'<div class="inner title"><span style="font-size: {size}px">{_esc(beat.text)}</span></div>'
    if beat.type == "stat_card":
        return (f'<div class="inner card"><div class="lab">{_esc(beat.label)}</div>'
                f'<div class="val">{_esc(beat.value)}</div><div class="sub">{_esc(beat.sub)}</div></div>')
    if beat.type == "duo_card":
        (lt, ls), (rt, rs) = beat.left, beat.right
        side = '<div><div class="val">{}</div><div class="sub">{}</div></div>'
        return (f'<div class="inner card"><div class="lab">{_esc(beat.label)}</div><div class="duo">'
                f'{side.format(_esc(lt), _esc(ls))}<div class="vs">VS</div>{side.format(_esc(rt), _esc(rs))}</div></div>')
    if beat.type == "tag":
        return f'<div class="inner tag"><span>{_esc(beat.text)}</span></div>'
    if beat.type == "sticker":
        return f'<div class="inner sticker">{_esc(beat.emoji)}</div>'
    raise ValueError(f"beat {rb.index}: unknown type {beat.type!r}")


def _overlay_tweens(ov: Overlay, canvas: Canvas) -> list[str]:
    sel = f"#ov-b{ov.asset} .inner"
    start, end = ov.start, ov.end
    if ov.anim == "slide":
        enter = f'tl.fromTo("{sel}", {{x: -{canvas.px(260)[:-2]}, opacity: 0}}, {{x: 0, opacity: 1, duration: 0.4, ease: "power3.out"}}, {start:.3f});'
    elif ov.anim in ("pop", "pop_bob"):
        enter = f'tl.fromTo("{sel}", {{scale: 0.5, opacity: 0}}, {{scale: 1, opacity: 1, duration: 0.45, ease: "back.out(1.8)"}}, {start:.3f});'
    else:
        raise ValueError(f"overlay {ov.asset}: unknown anim {ov.anim!r}")
    tweens = [enter]
    if ov.anim == "pop_bob" and end - start > 1.2:
        bobs = max(1, int((end - start - 1.0) / 0.5))
        tweens.append(f'tl.to("{sel}", {{y: -{canvas.px(14)[:-2]}, duration: 0.5, yoyo: true, repeat: {bobs}, ease: "sine.inOut"}}, {start + 0.5:.3f});')
    tweens.append(f'tl.to("{sel}", {{opacity: 0, duration: {OVERLAY_EXIT_S}}}, {max(start, end - OVERLAY_EXIT_S - 0.02):.3f});')
    return tweens


def _window_markup(n: int, start: float, end: float, kind: str) -> tuple[str, list[str]]:
    el = (f'<div id="ov-w{n}" class="clip win {kind}" data-start="{start:.3f}" '
          f'data-duration="{end - start:.3f}" data-track-index="0"><div class="scrim"></div></div>')
    sel = f"#ov-w{n} .scrim"
    if kind == "title_bg":
        return el, [f'tl.set("{sel}", {{opacity: 1}}, {start:.3f});']
    return el, [
        f'tl.fromTo("{sel}", {{opacity: 0}}, {{opacity: 1, duration: {WINDOW_RAMP_S}}}, {start:.3f});',
        f'tl.to("{sel}", {{opacity: 0, duration: {WINDOW_RAMP_S}}}, {max(start, end - WINDOW_RAMP_S - 0.02):.3f});',
    ]


def _overlay_css(c: Canvas) -> str:
    return f"""
.win {{ position: absolute; inset: 0; }}
.scrim {{ position: absolute; inset: 0; opacity: 0; backdrop-filter: blur({c.px(14)}) brightness(0.55); }}
.win.title_bg .scrim {{ backdrop-filter: blur({c.px(18)}) brightness(0.45); }}
.beat {{ position: absolute; transform: translate(-50%, -50%); white-space: nowrap; }}
.title span {{ display: inline-block; font-weight: 900; letter-spacing: 2px;
  background: linear-gradient(90deg, #ff5fa2, #ff9a3c); -webkit-background-clip: text; background-clip: text;
  color: transparent; filter: drop-shadow(0 {c.px(6)} 0 rgba(0,0,0,.55)); }}
.card {{ background: #fff6e6; color: #2b1d12; border-radius: {c.px(28)}; padding: {c.px(36)} {c.px(64)};
  text-align: center; box-shadow: 0 {c.px(18)} {c.px(50)} rgba(0,0,0,.45); border: {c.px(5)} solid #ff9a3c; }}
.card .lab {{ font-weight: 700; font-size: {c.px(38)}; color: #e0457a; margin-bottom: {c.px(8)}; }}
.card .val {{ font-weight: 900; font-size: {c.px(86)}; line-height: 1.15; }}
.card .sub {{ font-weight: 700; font-size: {c.px(32)}; opacity: .75; }}
.duo {{ display: flex; gap: {c.px(56)}; align-items: center; }}
.duo .val {{ font-size: {c.px(72)}; }}
.vs {{ font-weight: 900; font-size: {c.px(54)}; color: #ff9a3c; }}
.tag span {{ display: inline-block; transform: rotate(-3deg); background: #fff3d6; color: #2b1d12;
  font-weight: 900; font-size: {c.px(48)}; padding: {c.px(14)} {c.px(30)}; border-radius: {c.px(10)};
  box-shadow: 0 {c.px(8)} 0 rgba(0,0,0,.35); }}
.sticker {{ font-size: {c.px(170)}; line-height: 1; filter: drop-shadow(0 {c.px(10)} {c.px(12)} rgba(0,0,0,.5)); }}
"""


def overlays_html(canvas: Canvas, beats: Sequence[ResolvedBeat], layers: Layers) -> str:
    """Overlay scene: blur/darken windows plus one animated graphic per beat."""
    by_index = {rb.index: rb for rb in beats}
    body: list[str] = []
    tweens: list[str] = []
    for n, win in enumerate(layers.windows):
        el, tw = _window_markup(n, win.start, win.end, win.kind)
        body.append(el)
        tweens += tw
    for ov in layers.overlays:
        rb = by_index.get(ov.asset)
        if rb is None:
            raise ValueError(f"overlay refers to unknown beat {ov.asset}")
        body.append(
            f'<div id="ov-b{ov.asset}" class="clip beat" data-start="{ov.start:.3f}" '
            f'data-duration="{ov.end - ov.start:.3f}" data-track-index="1" '
            f'style="left:{ov.cx * canvas.width:.0f}px;top:{ov.cy * canvas.height:.0f}px" '
            f'data-layout-allow-overflow>{_beat_inner(rb, canvas)}</div>'
        )
        tweens += _overlay_tweens(ov, canvas)
    return _scene("overlays", canvas, _overlay_css(canvas), body, tweens)


# -- captions ---------------------------------------------------------------

def captions_html(canvas: Canvas, entries: Sequence[tuple[float, float, str]]) -> str:
    """Caption scene: one timed group per subtitle entry, landscape bottom / portrait centre."""
    place = ("top: 50%; transform: translateY(-50%);" if canvas.portrait
             else f"bottom: {canvas.px(80)[:-2]}px;")
    size = 78 if canvas.portrait else 58
    css = f"""
.cap {{ position: absolute; left: 0; right: 0; {place} text-align: center; overflow: visible; }}
.cap span {{ display: inline-block; font-weight: 700; font-size: {canvas.px(size)}; line-height: 1.25; color: #fff;
  -webkit-text-stroke: {canvas.px(6)} #000; paint-order: stroke fill; }}
"""
    body, tweens = [], []
    for i, (start, end, text) in enumerate(entries):
        lines = "<br>".join(_esc(line) for line in text.splitlines())
        body.append(f'<div id="cap{i}" class="clip cap" data-start="{start:.3f}" '
                    f'data-duration="{end - start:.3f}" data-track-index="0"><span>{lines}</span></div>')
        tweens.append(f'tl.fromTo("#cap{i} span", {{opacity: 0}}, {{opacity: 1, duration: 0.08}}, {start:.3f});')
    return _scene("captions", canvas, css, body, tweens)
