"""Load the pixel layers of a layered PSD as straight-alpha RGBA arrays, keyed by layer name.

Each layer is padded with a transparent border (``TEX_PAD``) so a mesh built on
its alpha can grow a few pixels past the art without sampling clamped edge
texels. Clipping masks are resolved to the name of the base layer they clip to.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

TEX_PAD = 4   # transparent border around every layer texture, pixels


@dataclass(frozen=True)
class ArtLayer:
    name: str
    left: int            # canvas position of rgba[0, 0] (padding included)
    top: int
    rgba: np.ndarray     # (h, w, 4) uint8, straight alpha
    clip_to: str | None  # base layer of a clipping mask, else None

    @property
    def alpha(self) -> np.ndarray:
        return self.rgba[:, :, 3]

    @property
    def size(self) -> tuple[int, int]:
        return self.rgba.shape[1], self.rgba.shape[0]

    def alpha_bbox(self) -> tuple[int, int, int, int]:
        """Canvas (x0, y0, x1, y1) of the pixels with any alpha (x1/y1 exclusive)."""
        ys, xs = np.nonzero(self.alpha)
        if len(xs) == 0:
            raise ValueError(f"layer {self.name!r} is fully transparent")
        return (self.left + int(xs.min()), self.top + int(ys.min()),
                self.left + int(xs.max()) + 1, self.top + int(ys.max()) + 1)


@dataclass(frozen=True)
class ArtDocument:
    width: int
    height: int
    layers: dict[str, ArtLayer]

    def get(self, name: str) -> ArtLayer:
        try:
            return self.layers[name]
        except KeyError:
            raise KeyError(f"PSD has no layer named {name!r}") from None


def pad_rgba(rgba: np.ndarray, pad: int = TEX_PAD) -> np.ndarray:
    """A copy of ``rgba`` with a transparent ``pad``-pixel border."""
    return np.pad(rgba, ((pad, pad), (pad, pad), (0, 0)))


def _pixel_layers(psd) -> list:
    """Pixel layers in PSD order (bottom first), skipping groups and empty layers."""
    return [layer for layer in psd.descendants()
            if not layer.is_group() and layer.bbox != (0, 0, 0, 0)]


def _clip_bases(layers: list) -> dict[str, str]:
    """Map each clipping layer to the nearest non-clipping layer below it in the same parent."""
    bases: dict[str, str] = {}
    last_base: dict[int, str] = {}
    for layer in layers:
        parent = id(layer.parent)
        if layer.clipping and parent in last_base:
            bases[layer.name] = last_base[parent]
        elif not layer.clipping:
            last_base[parent] = layer.name
    return bases


def load_psd(path: Path) -> ArtDocument:
    """Read every pixel layer; duplicate names keep the first (bottom-most) layer."""
    from psd_tools import PSDImage

    if not path.is_file():
        raise FileNotFoundError(f"PSD not found: {path}")
    psd = PSDImage.open(path)
    pixel = _pixel_layers(psd)
    bases = _clip_bases(pixel)
    layers: dict[str, ArtLayer] = {}
    for layer in pixel:
        if layer.name in layers:
            logger.warning("puppet: duplicate PSD layer name %r, keeping the first", layer.name)
            continue
        rgba = np.asarray(layer.topil().convert("RGBA"), dtype=np.uint8)
        layers[layer.name] = ArtLayer(
            name=layer.name, left=layer.left - TEX_PAD, top=layer.top - TEX_PAD,
            rgba=pad_rgba(rgba), clip_to=bases.get(layer.name),
        )
    return ArtDocument(width=psd.width, height=psd.height, layers=layers)


def _mask_in(layer: ArtLayer, frame: ArtLayer) -> np.ndarray:
    """``layer``'s alpha > 0, placed in ``frame``'s pixel grid (cropped to it)."""
    out = np.zeros(frame.alpha.shape, dtype=bool)
    h, w = out.shape
    dx, dy = layer.left - frame.left, layer.top - frame.top
    src = layer.alpha > 0
    x0, y0 = max(dx, 0), max(dy, 0)
    x1, y1 = min(dx + src.shape[1], w), min(dy + src.shape[0], h)
    if x1 > x0 and y1 > y0:
        out[y0:y1, x0:x1] = src[y0 - dy: y1 - dy, x0 - dx: x1 - dx]
    return out


def bleed_under(base: ArtLayer, covers: list[ArtLayer], px: int = 3) -> ArtLayer:
    """Extend ``base``'s opaque colour ``px`` pixels into areas the ``covers`` paint over.

    Layers cut along a shared edge both fade to half alpha there, so the backdrop
    shows through as a hairline seam. Growing the lower layer under the upper one
    hides it, without changing the silhouette anywhere the covers do not reach.
    """
    from scipy import ndimage

    solid = base.alpha >= 250
    if not solid.any():
        return base
    covered = np.zeros(solid.shape, dtype=bool)
    for cover in covers:
        covered |= _mask_in(cover, base)
    dist, (iy, ix) = ndimage.distance_transform_edt(~solid, return_indices=True)
    grow = covered & (dist <= px) & ~solid
    rgba = base.rgba.copy()
    rgba[grow, :3] = base.rgba[iy[grow], ix[grow], :3]
    rgba[grow, 3] = 255
    return ArtLayer(name=base.name, left=base.left, top=base.top, rgba=rgba, clip_to=base.clip_to)
