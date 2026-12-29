"""The background layers' geometry (export/background.py) and the BC5 writer they use (export/dds.py)."""

import io

import numpy as np
from PIL import Image

from acr_map_generator.export import background as bg
from acr_map_generator.export.dds import write_bc5_dds
from acr_map_generator.export.terrain_mesh import triangulate


def _hills(x, y):
    return 60 * np.sin(x / 300) + 40 * np.cos(y / 220) + 0.05 * x


def _mesh(step=64.0, half=1024.0):
    g = np.arange(-half, half + 1, step)
    x, y = (q.ravel() for q in np.meshgrid(g, g))
    return bg.Mesh(np.column_stack([x, y, _hills(x, y)]), triangulate(np.column_stack([x, y])))


def test_mesh_height_is_the_drawn_triangles():
    m = _mesh()
    corner = np.array([[64.0, 128.0], [-512.0, 0.0]])
    assert np.allclose(m.height(corner), _hills(*corner.T))
    # along a grid edge: straight between its ends, not the hill's own height
    assert np.isclose(m.height(np.array([[96.0, 128.0]]))[0], (_hills(64.0, 128.0) + _hills(128.0, 128.0)) / 2)
    assert np.isnan(m.height(np.array([[5000.0, 0.0]]))[0])


def test_vista_normal_gives_the_terrain_back(monkeypatch):
    """The mesh's normal bent by the map, in the frame the builder's tangents make, is the terrain's."""
    monkeypatch.setattr(bg, "NORMAL_PX", 256)
    m = _mesh()
    xy = bg.vista_normal(_hills, m, -1024.0, 1024.0, (2048.0, 2048.0))
    c = (np.arange(256) + 0.5) * 8 - 1024
    x, y = np.meshgrid(c, -c)
    p = np.column_stack([x.ravel(), y.ravel()])
    n = m.normal(p)
    east = np.array([1.0, 0, 0]) - n * n[:, :1]
    east /= np.linalg.norm(east, axis=1, keepdims=True)
    south = np.array([0, -1.0, 0]) - n * -n[:, 1:2]
    south -= east * (south * east).sum(1, keepdims=True)
    south /= np.linalg.norm(south, axis=1, keepdims=True)
    a, b = xy.reshape(-1, 2).T
    got = east * a[:, None] + south * b[:, None] + n * np.sqrt(1 - a**2 - b**2)[:, None]
    want = np.column_stack(
        [-60 / 300 * np.cos(p[:, 0] / 300) - 0.05, 40 / 220 * np.sin(p[:, 1] / 220), np.ones(len(p))]
    )
    want /= np.linalg.norm(want, axis=1, keepdims=True)
    inner = (np.abs(p) < 900).all(1)
    off = np.degrees(np.arccos(np.clip((got * want).sum(1), -1, 1)))[inner]
    plain = np.degrees(np.arccos(np.clip((n * want).sum(1), -1, 1)))[inner]
    assert off.max() < 0.2 < plain.max()


def test_bc5_reads_back(tmp_path):
    t = np.linspace(-0.6, 0.6, 64)
    xy = np.dstack(np.meshgrid(t, t[::-1]))
    size = write_bc5_dds(tmp_path / "n.dds", xy)
    data = (tmp_path / "n.dds").read_bytes()
    assert size == len(data) == 128 + 16 * (256 + 64 + 16 + 4 + 1 + 1 + 1)
    img = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))[..., :2] / 127.5 - 1
    assert np.abs(img - xy).max() < 0.02


def test_thin_keeps_the_gap():
    p = np.random.default_rng(1).uniform(0, 200, (800, 2))
    kept = p[bg.thin(p, 12.0, taken=np.array([[100.0, 100.0]]))]
    d = np.hypot(*(kept[:, None] - kept[None]).transpose(2, 0, 1)) + np.eye(len(kept)) * 99
    assert d.min() >= 12 and np.hypot(*(kept - 100).T).min() >= 12
