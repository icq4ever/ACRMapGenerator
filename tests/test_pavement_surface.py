"""What a pavement is made of, told from made-up ground covers and photos (process/pavement_surface.py)."""

import json

import numpy as np
import pytest

from acr_map_generator.core.registry import BUILT, SEALED, UNSEALED
from acr_map_generator.process import pavement_surface as ps
from acr_map_generator.process.pavements import Run

ROAD = (100.0, 100.0, 104.0)
GREY, SAND, PALE = (104.0, 104.0, 107.0), (134.0, 128.0, 121.0), (136.0, 136.0, 139.0)


class Cover:
    def __init__(self, code=lambda x: SEALED, known=lambda x: True):
        self._code, self._known = np.vectorize(code), np.vectorize(known)

    def at(self, x, y):
        return self._code(x)

    def known(self, x, y):
        return self._known(x)


class Picture:
    """The road's colour as far as the kerb (y = 3), and beyond it the one of colour(m along)."""

    def __init__(self, colour):
        self._colour = colour

    def at(self, x, y):
        return np.array([ROAD if abs(b) < 3 else self._colour(a) for a, b in zip(x, y)], float)


class Tree:
    def __init__(self, over):
        self._over = np.vectorize(over)

    def at(self, x, y):
        return np.where(self._over(x), 8.0, 0.0)


def _run(a=0.0, b=40.0):
    return Run(a, b, 0.1, 1.5, np.array([a, b]), np.array([3.0, 3.0]))


def _told(*runs, cover=None, colour=lambda x: GREY, trees=None, right=()):
    place = lambda side, m, off: np.column_stack([m, off if side == "left" else -off])  # noqa: E731
    ps.choose({"left": list(runs), "right": list(right)}, place, cover, colour and Picture(colour), trees)
    return [r.surface for r in (*runs, *right)]


@pytest.mark.parametrize(("colour", "surface"), [(GREY, "asphalt"), (SAND, "beige"), (PALE, "slabs")])
def test_sealed_ground_has_the_nearest_colour_beside_the_roads(colour, surface):
    assert _told(_run(), cover=Cover(), colour=lambda x: colour) == [surface]


def test_the_ground_cover_tells_gravel_and_grass_whatever_the_photo():
    assert _told(_run(), cover=Cover(lambda x: UNSEALED), colour=lambda x: PALE) == ["gravel"]
    assert _told(_run(), cover=Cover(lambda x: 0), colour=lambda x: PALE) == ["grass"]
    assert _told(_run(), cover=Cover(lambda x: SEALED if x < 25 else 0)) == ["asphalt"]  # most of it


def test_a_car_or_a_shadow_on_it_does_not_count():
    assert _told(_run(), cover=Cover(), colour=lambda x: (20, 20, 25) if x < 30 else SAND) == ["beige"]
    assert _told(_run(), cover=Cover(), colour=lambda x: (250, 20, 20) if x < 6 else GREY) == ["asphalt"]


def test_what_is_under_a_tree_is_left_out():
    cover = Cover(lambda x: 0 if x < 30 else SEALED)
    assert _told(_run(), cover=cover) == ["grass"]
    assert _told(_run(), cover=cover, trees=Tree(lambda x: x < 30)) == ["asphalt"]


def test_one_hidden_by_trees_has_its_neighbours_surface():
    hidden = Tree(lambda x: 50 <= x < 90)
    colour = lambda x: SAND if x < 45 else PALE  # noqa: E731
    runs = [_run(0, 40), _run(50, 90), _run(120, 160)]
    assert _told(*runs, cover=Cover(), colour=colour, trees=hidden) == ["beige", "beige", "slabs"]
    # one across the road counts only when its own side has none
    assert _told(_run(50, 90), cover=Cover(), colour=colour, trees=hidden, right=[_run(120, 160)])[0] == "slabs"


def test_without_a_ground_cover_the_photo_tells_grass():
    assert _told(_run(), colour=lambda x: (90.0, 120.0, 80.0)) == ["grass"]
    assert _told(_run(), cover=Cover(lambda x: 0, lambda x: False), colour=lambda x: SAND) == ["beige"]


def test_without_a_photo_sealed_ground_is_asphalt():
    assert _told(_run(), cover=Cover(), colour=None) == ["asphalt"]
    assert _told(_run(), colour=None) == ["asphalt"]
    assert _told() == []


def test_a_roof_over_it_is_not_the_ground():
    assert _told(_run(), cover=Cover(lambda x: BUILT if x < 30 else UNSEALED)) == ["gravel"]


def test_the_photo_and_the_trees_are_read_at_their_place(tmp_path):
    import rasterio
    from PIL import Image

    rgb = np.zeros((4, 4, 3), np.uint8)
    rgb[0, 3], rgb[3, 0] = (10, 20, 30), (40, 50, 60)
    Image.fromarray(rgb).save(tmp_path / "a.png")
    tile = {"tier": "high", "file": "a.png", "bounds": [100, 200, 104, 204]}
    far = {"tier": "low", "file": "none.png", "bounds": [0, 0, 1000, 1000]}
    (tmp_path / "photo.json").write_text(
        json.dumps({"tiers": [{"name": "high"}, {"name": "low"}], "tiles": [tile, far]})
    )
    got = ps.Photo(tmp_path / "photo.json").at(
        np.array([103.5, 100.5, 101.5, 50.0]), np.array([203.5, 200.5, 202.5, 50.0])
    )
    assert got[:2].tolist() == [[10, 20, 30], [40, 50, 60]] and np.isnan(got[2:]).all()

    z = np.full((4, 4), -99999, np.float32)
    z[0, 3] = 7
    with rasterio.open(
        tmp_path / "t.tif", "w", driver="GTiff", width=4, height=4, count=1, dtype="float32", nodata=-99999,
        transform=rasterio.transform.from_origin(100, 204, 1, 1),
    ) as d:  # fmt: skip
        d.write(z, 1)
    index = {"tile_m": 4.0, "tiles": [{"file": "t.tif", "ix": 25, "iy": 50}]}
    (tmp_path / "trees.json").write_text(json.dumps(index))
    assert ps.Trees(tmp_path / "trees.json").at(
        np.array([103.5, 100.5, 0.0]), np.array([203.5, 200.5, 0.0])
    ).tolist() == [7, 0, 0]
