"""Auto-mesh a layer from its alpha: contour points plus an interior grid, Delaunay-triangulated.

The mask is grown by ``GROW`` pixels so anti-aliased edges sit inside the mesh.
Triangles whose centroid or edge midpoints fall outside the (slightly wider)
mask are dropped, so concave shapes (hair strands, arm gaps) do not get bridged
by long slivers that would drag unrelated pixels along when the mesh deforms.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage
from scipy.spatial import Delaunay
from skimage.measure import approximate_polygon, find_contours

ALPHA_MIN = 4          # alpha above this counts as art
GROW = 2               # mask dilation before contouring, pixels
CONTOUR_TOLERANCE = 1.0
MIN_STEP, MAX_STEP = 4, 48


@dataclass(frozen=True)
class Mesh:
    vertices: np.ndarray   # (n, 2) float, canvas pixels
    uvs: np.ndarray        # (n, 2) float, 0..1 over the layer texture
    triangles: np.ndarray  # (m, 3) int


def auto_step(mask: np.ndarray) -> int:
    """Grid spacing that gives roughly a dozen vertices across the shape."""
    area = float(mask.sum())
    return int(np.clip(round(np.sqrt(area) / 12), MIN_STEP, MAX_STEP))


def _resample(poly: np.ndarray, spacing: float) -> np.ndarray:
    """Insert points so no polygon edge is longer than ``spacing``."""
    out = []
    for a, b in zip(poly[:-1], poly[1:]):
        n = max(1, int(np.ceil(np.linalg.norm(b - a) / spacing)))
        out.extend(a + (b - a) * k / n for k in range(n))
    return np.array(out) if out else poly


def contour_points(grown: np.ndarray, spacing: float) -> np.ndarray:
    """(row, col) points along every outline of the mask, simplified then evenly resampled."""
    padded = np.pad(grown.astype(float), 1)
    points = []
    for contour in find_contours(padded, 0.5):
        simple = approximate_polygon(contour, tolerance=CONTOUR_TOLERANCE)
        if len(simple) >= 3:
            points.append(_resample(simple, spacing) - 1)
    return np.concatenate(points) if points else np.zeros((0, 2))


def interior_points(grown: np.ndarray, step: int) -> np.ndarray:
    """Grid points at least ``0.4 * step`` inside the mask edge."""
    inside = ndimage.distance_transform_edt(grown) > step * 0.4
    rows, cols = np.mgrid[step // 2: grown.shape[0]: step, step // 2: grown.shape[1]: step]
    keep = inside[rows, cols]
    return np.stack([rows[keep], cols[keep]], axis=1).astype(float)


def _inside(mask: np.ndarray, rc: np.ndarray) -> np.ndarray:
    r = np.clip(np.round(rc[..., 0]).astype(int), 0, mask.shape[0] - 1)
    c = np.clip(np.round(rc[..., 1]).astype(int), 0, mask.shape[1] - 1)
    return mask[r, c]


def keep_triangles(points: np.ndarray, tris: np.ndarray, loose: np.ndarray) -> np.ndarray:
    """Triangles whose centroid and three edge midpoints lie in ``loose``."""
    corners = points[tris]                                   # (m, 3, 2)
    centroid = corners.mean(axis=1)
    mids = (corners + np.roll(corners, -1, axis=1)) / 2
    ok = _inside(loose, centroid) & _inside(loose, mids).all(axis=1)
    return tris[ok]


def _compact(points: np.ndarray, tris: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    used = np.unique(tris)
    remap = np.full(len(points), -1)
    remap[used] = np.arange(len(used))
    return points[used], remap[tris]


def build_mesh(alpha: np.ndarray, left: int, top: int, step: int | None = None) -> Mesh:
    """Triangulate the art in ``alpha`` (a padded layer texture placed at canvas ``left, top``)."""
    mask = alpha > ALPHA_MIN
    if not mask.any():
        raise ValueError("cannot mesh an empty layer")
    grown = ndimage.binary_dilation(mask, iterations=GROW)
    loose = ndimage.binary_dilation(grown, iterations=2)
    step = step or auto_step(mask)
    points = np.concatenate([contour_points(grown, step * 0.75), interior_points(grown, step)])
    points = np.unique(np.round(points * 2) / 2, axis=0)
    if len(points) < 3:
        raise ValueError("layer too small to mesh")
    tris = keep_triangles(points, Delaunay(points).simplices, loose)
    if len(tris) == 0:
        raise ValueError("meshing left no triangles")
    points, tris = _compact(points, tris)
    h, w = alpha.shape
    # a point at pixel index (r, c) is that pixel's centre: canvas c + 0.5, texture (c + 0.5) / w
    xy = np.stack([points[:, 1] + 0.5 + left, points[:, 0] + 0.5 + top], axis=1)
    uv = np.stack([(points[:, 1] + 0.5) / w, (points[:, 0] + 0.5) / h], axis=1)
    return Mesh(vertices=xy, uvs=np.clip(uv, 0, 1), triangles=tris.astype(np.int32))
