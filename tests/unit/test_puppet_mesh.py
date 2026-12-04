"""Auto-mesh builder: coverage of every art pixel, no bridging of gaps, UV/position agreement."""

from __future__ import annotations

import numpy as np
import pytest
from skimage.draw import disk, polygon

from content_farm.puppet.mesh import auto_step, build_mesh
from content_farm.puppet.psd_layers import ArtLayer, bleed_under, pad_rgba


def _raster_triangles(mesh, left: int, top: int, shape) -> np.ndarray:
    covered = np.zeros(shape, dtype=bool)
    for tri in mesh.triangles:
        pts = mesh.vertices[tri]
        rr, cc = polygon(pts[:, 1] - top - 0.5, pts[:, 0] - left - 0.5, shape)
        covered[rr, cc] = True
        covered[np.round(pts[:, 1] - top - 0.5).astype(int).clip(0, shape[0] - 1),
                np.round(pts[:, 0] - left - 0.5).astype(int).clip(0, shape[1] - 1)] = True
    return covered


def _disc_alpha(size=120, radius=40) -> np.ndarray:
    alpha = np.zeros((size, size), np.uint8)
    rr, cc = disk((size / 2, size / 2), radius)
    alpha[rr, cc] = 255
    return alpha


def test_mesh_covers_every_opaque_pixel():
    alpha = _disc_alpha()
    mesh = build_mesh(alpha, left=10, top=20)
    covered = _raster_triangles(mesh, 10, 20, alpha.shape)
    assert covered[alpha > 4].all()


def test_mesh_does_not_bridge_two_separate_blobs():
    alpha = np.zeros((80, 200), np.uint8)
    alpha[20:60, 10:50] = 255
    alpha[20:60, 150:190] = 255
    mesh = build_mesh(alpha, left=0, top=0, step=8)
    covered = _raster_triangles(mesh, 0, 0, alpha.shape)
    assert not covered[:, 80:120].any()
    assert covered[alpha > 0].all()


def test_uvs_match_vertex_positions():
    alpha = _disc_alpha()
    left, top = 300, 400
    mesh = build_mesh(alpha, left=left, top=top)
    h, w = alpha.shape
    np.testing.assert_allclose(mesh.uvs[:, 0] * w + left, mesh.vertices[:, 0], atol=1e-6)
    np.testing.assert_allclose(mesh.uvs[:, 1] * h + top, mesh.vertices[:, 1], atol=1e-6)
    assert mesh.uvs.min() >= 0 and mesh.uvs.max() <= 1


def test_triangles_index_existing_vertices_and_have_area():
    mesh = build_mesh(_disc_alpha(), 0, 0)
    assert mesh.triangles.max() < len(mesh.vertices)
    corners = mesh.vertices[mesh.triangles]
    a, b = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    area = np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) / 2
    assert (area > 0).all()


def test_empty_layer_is_rejected():
    with pytest.raises(ValueError):
        build_mesh(np.zeros((10, 10), np.uint8), 0, 0)


def test_auto_step_is_clamped():
    assert auto_step(np.ones((2, 2), bool)) == 4
    assert auto_step(np.ones((4000, 4000), bool)) == 48


def test_bleed_under_grows_only_where_covered():
    base = np.zeros((10, 20, 4), np.uint8)
    base[:, :10] = (200, 100, 50, 255)
    base_layer = ArtLayer("base", 0, 0, pad_rgba(base, 0), None)
    cover = np.zeros((10, 5, 4), np.uint8)
    cover[:5, :, 3] = 255                    # covers the top half, columns 10..14
    grown = bleed_under(base_layer, [ArtLayer("cover", 10, 0, cover, None)], px=2)
    assert (grown.alpha[:5, 10:12] == 255).all()
    assert (grown.rgba[:5, 10:12, :3] == (200, 100, 50)).all()
    assert (grown.alpha[5:, 10:] == 0).all()   # uncovered: silhouette unchanged
    assert (grown.alpha[:5, 12:] == 0).all()   # beyond px
    assert (base_layer.alpha[:, 10:] == 0).all()  # input untouched
