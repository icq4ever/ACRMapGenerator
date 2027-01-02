"""The painted lines read in the aerial photos (process/road_paint.py and paint_*.py), on a drawn photo of a known road,
and where the photos come from (process/road_photos.py)."""

import io
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from scipy.ndimage import gaussian_filter, gaussian_filter1d, map_coordinates

from acr_map_generator.core import manifest, registry
from acr_map_generator.core.stage import RoadLinesConfig
from acr_map_generator.export import road_marks as rm
from acr_map_generator.job import Cancelled
from acr_map_generator.process import paint_islands, paint_junctions, paint_lines, road_paint, road_photos
from acr_map_generator.process.paint_junctions import Bar
from acr_map_generator.process.paint_road import Road, Ways

LONG = 400.0
FINE = 0.05  # m per pixel of the drawing, before the camera's blur
CROSSING = 120.0  # m along the road
MOUTH = 250.0


class Drawn(road_photos.Photos):
    """A photo at 20 cm of a road to the east along N = 0, on E 0..400, with a side road to the north."""

    def __init__(self, paint, half=3.5):
        self.x0, self.y1 = -20.0, 50.0
        w, h = int((LONG + 40) / FINE), int(80 / FINE)
        e = self.x0 + (np.arange(w) + 0.5) * FINE
        n = self.y1 - (np.arange(h) + 0.5) * FINE
        rng = np.random.default_rng(1)
        ground = np.full((h, w), 60.0, np.float32)
        ground[np.abs(n) < half] = 110
        ground[np.ix_((n > 0), np.abs(e - MOUTH) < 3.0)] = 110
        for e0, e1, n0, n1, *light in paint:
            ground[np.ix_((n > n0) & (n < n1), (e > e0) & (e < e1))] = light[0] if light else 215
        k = int(road_photos.RES / FINE)
        g = gaussian_filter(ground, 0.5 * k)[k // 2 :: k, k // 2 :: k]
        self.picture = g + rng.normal(0, 1.5, g.shape)

    def rgb(self, p):
        p = np.asarray(p, float)
        at = [(self.y1 - p[..., 1]) / road_photos.RES - 0.5, (p[..., 0] - self.x0) / road_photos.RES - 0.5]
        v = map_coordinates(self.picture, at, np.float32, order=1, mode="nearest")
        return np.stack([v, v, v], axis=-1)


def dashes(period=13.0):
    return [(a, a + 3, -0.07, 0.07) for a in np.arange(2, LONG - 3, period)]


def the_road(paved=True):
    x = np.arange(0, LONG + 1, 2.0)
    cl, half = np.column_stack([x, np.zeros(len(x))]), np.full(len(x), 3.5)
    side = np.column_stack([np.full(41, MOUTH), np.arange(0, 41.0)])
    way = lambda name, kind, line: {  # noqa: E731
        "properties": {"highway": kind, "name": name},
        "geometry": {"coordinates": line.tolist()},
    }
    ways = Ways([way("Main", "secondary", cl), way("Side", "residential", side)])
    return Road(cl, half, half, np.full(len(x), paved), [side], None, ways)


def of(lines, kind):
    return [np.asarray(p) for k, p, *_ in lines if k == kind]


@pytest.fixture(scope="module")
def town():
    """Dashes, a crossing of seven bands at 120 m, a give-way line at the side road's mouth."""
    bands = [(CROSSING, CROSSING + 3, y - 0.25, y + 0.25) for y in np.arange(-3, 3.1)]
    clear = [q for q in dashes() if q[1] < CROSSING - 1 or q[0] > CROSSING + 4]
    give_way = [(MOUTH - 3 + k, MOUTH - 2.5 + k, 3.45, 3.95) for k in range(6)]
    return road_paint.read(the_road(), Drawn(clear + bands + give_way))


def test_the_dashes_of_the_centre_line_are_found_in_their_place(town):
    centre = of(town[0], "centre")
    main = [p for p in centre if np.abs(p[:, 1]).max() < 0.2 and np.abs(p[:, 0] - CROSSING).min() > 5]
    assert len(main) == pytest.approx(30, abs=1)
    assert all(abs(np.ptp(p[:, 0]) - 3) < 0.8 for p in main)
    starts = np.array([p[:, 0].min() for p in main])
    off = (starts - 2 + 6.5) % 13 - 6.5
    assert np.abs(off).max() < 0.7


def test_a_crossing_is_read_band_by_band(town):
    bands = of(town[0], "crossing")
    assert 7 <= len(bands) <= 8
    middles = np.array([p.mean(0) for p in bands])
    assert middles[:, 0] == pytest.approx(CROSSING + 1.5, abs=0.4)
    assert np.sort(middles[:, 1])[:7] == pytest.approx(np.arange(-3, 3.1), abs=0.15)
    assert [np.hypot(*(p[1] - p[0])) for p in bands] == pytest.approx([3.0] * len(bands), abs=0.5)


def test_a_give_way_line_is_told_from_a_stop_line(town):
    blocks = of(town[0], "give way")
    assert 5 <= len(blocks) <= 7 and not of(town[0], "stop")
    assert np.mean(blocks, axis=(0, 1)) == pytest.approx([MOUTH - 0.25, 3.7], abs=0.6)
    stop = [(MOUTH - 3, MOUTH + 3, 3.45, 3.95)]
    lines, _, _ = road_paint.read(the_road(), Drawn(dashes() + stop))
    assert len(of(lines, "stop")) == 1 and not of(lines, "give way")
    assert np.ptp(of(lines, "stop")[0][:, 0]) == pytest.approx(6, abs=0.8)


def test_a_bare_road_has_no_line():
    lines, shapes, _ = road_paint.read(the_road(), Drawn([]))
    assert not lines and not shapes


def test_nothing_is_read_on_loose_ground():
    lines, _, _ = road_paint.read(the_road(paved=False), Drawn(dashes()))
    assert not [p for p in of(lines, "centre") if np.abs(p[:, 1]).max() < 0.5]


def test_a_solid_line_goes_on_under_what_hides_it():
    photo = Drawn([(2, LONG - 2, -0.07, 0.07)])
    a = int((180 - photo.x0) / road_photos.RES)
    photo.picture[:, a : a + 60] = 40 + np.random.default_rng(2).normal(0, 12, (photo.picture.shape[0], 60))
    lines, _, _ = road_paint.read(the_road(), photo)
    along = np.concatenate([np.arange(p[:, 0].min(), p[:, 0].max(), 0.5) for p in of(lines, "centre") if len(p) > 1])
    assert np.isin(np.arange(185, 190), np.round(along)).all()


def test_worn_paint_is_told_from_fresh():
    assert paint_lines.wear_of(0.6) == 1 and paint_lines.wear_of(0.05) == 5
    assert [paint_lines.wear_of(x) for x in (0.5, 0.4, 0.3, 0.2, 0.1)] == [1, 2, 3, 4, 5]


def test_road_lines_settings_leave_lines_out_of_those_read():
    p = np.array([[0.0, 0.0], [5.0, 0.0]])
    read = rm.Marks([(k, p, 0.12, 1) for k in ("centre", "edge", "stop")], [("arrow", np.zeros((1, 3, 2)), (1, 0), 1)])
    rules = rm.Marks([("centre", p + 1, 0.12, 1), ("edge", p + 2, 0.12, 1)])
    kinds = lambda **cfg: [x[0] for m in [rm.chosen(read, rules, RoadLinesConfig(**cfg))] for x in m.lines + m.shapes]  # noqa: E731
    assert kinds() == ["centre", "edge", "stop", "arrow"]
    assert kinds(edges=False) == ["centre", "stop", "arrow"]
    assert kinds(centre="none") == ["edge", "stop"]
    dashed = rm.chosen(read, rules, RoadLinesConfig(centre="dashed"))
    assert [x[1][0, 0] for x in dashed.lines if x[0] == "centre"] == [1.0]


def test_the_rules_centre_line_takes_the_place_of_the_one_read_only_where_it_is():
    x = np.arange(0, 101, 2.0)
    line = lambda y: np.column_stack([x, np.full(len(x), y)])  # noqa: E731
    read = rm.Marks([("centre", line(0.3), 0.12, 3), ("side centre", line(4), 0.12, 2)])
    dashes = [("centre", line(0)[a : a + 3], 0.12, 1) for a in (0, 6, 12, 18)]
    got = rm.chosen(read, rm.Marks(dashes), RoadLinesConfig(centre="dashed")).lines
    assert sum(k == "side centre" for k, *_ in got) == 1 and sum(p[0, 1] == 0 for _, p, *_ in got) == 4
    left = [p for k, p, *_ in got if k == "centre" and p[0, 1] == 0.3]
    assert len(left) == 1 and left[0][0, 0] > 48 and left[0][-1, 0] == 100
    assert not rm.chosen(read, rm.Marks(dashes), RoadLinesConfig(centre="none")).lines


def jpeg():
    out = io.BytesIO()
    Image.fromarray(np.random.default_rng(0).integers(0, 255, (64, 64, 3), np.uint8)).save(out, "JPEG")
    return out.getvalue()


JPEG = jpeg()


class Source:
    info = SimpleNamespace(id="ign_bdortho", res=0.2)
    bad = cut = ()
    fails_after = 99

    def fetch_jpeg(self, bounds, px, crs):
        self.asked.append(bounds[:2])
        self.fails_after -= 1
        if self.fails_after < 0 or len(self.asked) in self.bad:
            raise RuntimeError("server down")
        return JPEG[: len(JPEG) // 2] if len(self.asked) in self.cut else JPEG


@pytest.fixture
def stage(tmp_path, monkeypatch):
    source = Source()
    source.asked = []
    monkeypatch.setattr(registry, "select", lambda kind, area: source)
    monkeypatch.setattr(manifest, "made_by", lambda area, kind: "ign_bdortho")
    monkeypatch.setattr("acr_map_generator.process.junctions._guide", lambda area: np.array([[0.0, 0.0], [600.0, 0.0]]))
    monkeypatch.setattr("acr_map_generator.process.junctions.side_road_lines", lambda stage: [])
    layers = {}
    monkeypatch.setattr(manifest, "record", lambda area, provider, file, kind: layers.update({kind: file}))
    monkeypatch.setattr(manifest, "layer_path", lambda area, kind: layers.get(kind))
    kept = {"steps": {}}
    monkeypatch.setattr(manifest, "load", lambda area: kept)
    monkeypatch.setattr(manifest, "save", lambda area, m: None)
    area = SimpleNamespace(crs="EPSG:2154", kind_dir=lambda kind: tmp_path / kind)
    return SimpleNamespace(area=area, source=source, config=SimpleNamespace(road_lines=RoadLinesConfig()))


def test_what_a_failed_server_left_out_is_asked_for_again(stage):
    index = road_photos.fetch(stage)
    whole = road_photos.tiles(stage.area)
    assert len(whole) > 6 and road_photos.failed(stage.area) is None
    for k in whole:
        (index.parent / road_photos.TIER.file(*k)).unlink()
    assert road_photos.failed(stage.area)["missing"] == len(whole)
    stage.source.asked.clear()
    stage.source.fails_after = 2
    road_photos.fetch(stage)
    assert len(road_photos.tiles(stage.area)) == 2
    assert len(stage.source.asked) == 2 + road_photos.GIVE_UP
    assert road_photos.failed(stage.area)["missing"] == len(whole) - 2
    stage.source.fails_after = 99
    road_photos.fetch(stage)
    assert road_photos.tiles(stage.area) == whole and road_photos.failed(stage.area) is None


def test_a_photo_cut_short_is_asked_for_again(stage):
    stage.source.cut = (2,)
    road_photos.fetch(stage)
    assert road_photos.failed(stage.area)["missing"] == 1
    road_photos.fetch(stage)
    assert road_photos.failed(stage.area) is None


def test_a_list_of_photos_that_does_not_read_is_written_again(stage):
    index = road_photos.fetch(stage)
    whole = road_photos.tiles(stage.area)
    index.write_text('{"crs": "EPSG:2154", "wan')
    assert road_photos.failed(stage.area) and not road_photos.tiles(stage.area)
    road_photos.fetch(stage)
    assert road_photos.tiles(stage.area) == whole and road_photos.failed(stage.area) is None


def test_one_tile_that_fails_does_not_stop_the_others(stage):
    stage.source.bad = (2,)
    road_photos.fetch(stage)
    assert road_photos.failed(stage.area)["missing"] == 1
    assert len(road_photos.tiles(stage.area)) == len(stage.source.asked) - 1


def test_a_fetch_that_brings_nothing_leaves_the_marks_up_to_date(stage, monkeypatch):
    from acr_map_generator import pipeline

    monkeypatch.setattr("acr_map_generator.core.road_edges.read_edges", lambda path: None)
    stage.path, stage.config.route = None, SimpleNamespace(surface="TarmacSmooth", surfaces=[])
    stage.source.bad = (1,)
    road_photos.fetch(stage)
    before = pipeline._road_marks_params(stage)
    stage.source.fails_after = 0
    road_photos.fetch(stage)
    assert pipeline._road_marks_params(stage) == before
    stage.source.fails_after = 99
    road_photos.fetch(stage)
    assert pipeline._road_marks_params(stage) != before


def test_a_slow_failing_server_is_given_up(stage, monkeypatch):
    clock = iter(np.arange(0, 1e6, 100.0))
    monkeypatch.setattr(road_photos.time, "monotonic", lambda: next(clock))
    stage.source.bad = (1, 3, 5, 7, 9)
    road_photos.fetch(stage)
    assert len(stage.source.asked) == 7


def test_a_server_that_gives_out_leaves_one_hole(stage, monkeypatch):
    monkeypatch.setattr(road_photos.random, "randrange", lambda n: n // 2)
    stage.source.fails_after = 4
    road_photos.fetch(stage)
    _, wanted = road_photos._wanted_tiles(stage.area)
    at = [wanted.index(k) for k in road_photos.tiles(stage.area)]
    assert at == list(range(len(wanted) // 2, len(wanted) // 2 + 4))


def test_a_fetch_cancelled_for_another_road_is_to_run_again(stage, monkeypatch):
    steps = manifest.load(stage.area)["steps"]
    road_photos.fetch(stage)
    steps["road_photos"] = {"fingerprint": "a"}
    road_photos.fetch(stage)
    assert "road_photos" in steps  # the same road: as it was

    def cancelled():
        raise Cancelled

    moved = np.array([[0.0, 900.0], [600.0, 900.0]])
    monkeypatch.setattr("acr_map_generator.process.junctions._guide", lambda area: moved)
    monkeypatch.setattr(road_photos, "check_cancelled", cancelled)
    with pytest.raises(Cancelled):
        road_photos.fetch(stage)
    assert "road_photos" not in steps


def test_a_cancelled_fetch_keeps_what_it_got(stage, monkeypatch):
    def cancelled():
        if len(stage.source.asked) == 3:
            raise Cancelled

    monkeypatch.setattr(road_photos, "check_cancelled", cancelled)
    with pytest.raises(Cancelled):
        road_photos.fetch(stage)
    assert len(road_photos.tiles(stage.area)) == 3 and road_photos.failed(stage.area)["missing"] > 0
    assert len(road_photos.Photos.of(stage)._files) == 3


def test_a_photo_is_there_only_with_the_ground_around():
    photos = road_photos.Photos(Path(), [(0, 0)])
    step = road_photos.TIER.step
    p = np.array([[step / 2, step / 2], [step / 2, step - 1], [step / 2, step + 1]])
    assert photos.has(p).tolist() == [True, True, False] and photos.has(p, 3.0).tolist() == [True, False, False]


def test_a_failed_server_leaves_the_step_waiting_not_missing(stage):
    from acr_map_generator import pipeline

    stage.source.bad = (1,)
    road_photos.fetch(stage)
    why = pipeline._waiting(stage, pipeline.BY_NAME["road_photos"])
    assert why == pipeline.SERVER_FAILED.format(failed="ign_bdortho")
    assert pipeline._waiting(stage, pipeline.BY_NAME["road_marks"]) is None


def test_the_rules_lines_are_drawn_where_no_photo_is():
    x = np.arange(0, 101, 2.0)
    line = lambda y: np.column_stack([x, np.full(len(x), y)])  # noqa: E731
    unseen = np.column_stack([np.arange(50, 101, 2.0), np.zeros(26)])
    read = rm.Marks([("centre", line(0.3), 0.12, 3), ("stop", line(5)[:4], 0.5, 1)], unseen=unseen)
    rules = rm.Marks([("centre", line(0), 0.12, 1), ("edge", line(3), 0.12, 1)])
    got = rm.chosen(read, rules, RoadLinesConfig()).lines
    ends = {(k, p[0, 1]): (p[0, 0], p[-1, 0]) for k, p, *_ in got}
    assert ends[("centre", 0.3)] == (0, 42) and ends[("centre", 0)] == (44, 100)
    assert ends[("edge", 3)] == (44, 100) and ("stop", 5) in ends
    solid = rm.chosen(read, rules, RoadLinesConfig(centre="solid")).lines
    assert [len(p) for k, p, *_ in solid if k == "centre"] == [len(x)]


def edges(paint):
    road = the_road()
    strip = paint_lines.unroll(road.cl, Drawn(paint), *road_paint._main_road(road))
    drawn = paint_lines.edge_dashes(strip, paint_lines.Line(np.zeros(len(strip)), []))
    return np.array(sorted((p[:, 0].mean(), p[:, 1].mean()) for _, p, *_ in drawn))


GRAVEL = (0, LONG, -3.75, -3.35, 160)


@pytest.mark.parametrize("verge", [[], [GRAVEL]])
def test_the_dashes_along_an_edge_are_found_to_their_ends(verge):
    first = np.arange(100, 300, 6.5)
    got = edges(verge + [(a, a + 3, -3.4, -3.2) for a in first])
    assert len(got) == len(first)
    assert np.abs(got[:, 0] - first - 1.5).max() < 0.7 and np.abs(got[:, 1] + 3.3).max() < 0.25


def test_a_track_that_jumps_to_another_line_is_put_back():
    straight, x = np.zeros(400), np.arange(400)
    jump = np.interp(x, [150, 170, 230, 250], [0, 3, 3, 0])
    aside = np.interp(x, [150, 170, 230, 250], [0, 0.5, 0.5, 0])
    painted, bare = np.zeros(400, bool), np.ones(400, bool)
    assert np.abs(paint_lines._without_jumps(jump, straight, painted)).max() <= 0.1
    assert (paint_lines._without_jumps(aside, straight, painted) == aside).all()
    assert (paint_lines._without_jumps(jump, straight, bare) == jump).all()
    assert np.abs(paint_lines._without_jumps(jump, straight, x % 65 >= 15)).max() <= 0.1  # 3 m dashes, 10 m apart


def test_a_pale_verge_or_a_few_marks_are_no_edge_line():
    assert not len(edges([GRAVEL]))
    assert not len(edges([(a, a + 3, -3.4, -3.2) for a in 100 + 6.5 * np.arange(5)]))


def edge_row(ridge, ref=3.0, centre=0.0):
    n = len(ridge)
    return paint_lines._edge_row(ridge, np.full(n, ref), np.broadcast_to(np.asarray(centre, float), (n,)))


def ridge_with(starts, off, light, n=2000, ground=0.0):
    """How much brighter than beside (0-255), with 3 m dashes from these metres on."""
    ridge = np.full((n, len(paint_lines.OFF)), ground)
    j = int(paint_lines.column(np.array([off]))[0])
    for at in starts:
        a = int(at / paint_lines.STEP)
        ridge[a : a + 15, j - 1 : j + 2] = light
    return ridge


def test_dashes_filled_in_do_not_make_a_row():
    beat = 100 + 6.5 * np.arange(12)
    assert len(edge_row(ridge_with(beat, 3.0, 40.0))) == 12
    assert not edge_row(ridge_with(beat[[0, 1, 3, 4, 6, 8]], 3.0, 40.0))


def test_clean_dashes_are_taken_before_a_brighter_verge():
    beat = 100 + 6.5 * np.arange(12)
    both = np.maximum(ridge_with(beat, 3.0, 20.0), ridge_with(beat, 3.8, 40.0))
    j = int(paint_lines.column(np.array([3.8]))[0])
    both[:, j - 1 : j + 2] = np.maximum(both[:, j - 1 : j + 2], 18.0)
    assert {round(off, 1) for _, off in edge_row(both)} <= {2.9, 3.0, 3.1}


def test_a_row_does_not_go_on_over_the_centre_line_or_fainter_ground():
    beat = 100 + 6.5 * np.arange(10)
    more = beat[-1] + 6.5 * np.arange(1, 8)
    at = [(m + 1.5) / paint_lines.STEP for m in beat]
    n = 2000
    walk = lambda ridge, centre, floor: paint_lines._to_its_ends(  # noqa: E731
        ridge, np.full(n, 3.0), np.full(n, centre), [(m, 3.0, floor) for m in at]
    )
    ridge = np.maximum(ridge_with(beat, 3.0, 40.0), ridge_with(more, 3.0, 14.0))
    assert len(walk(ridge, 0.0, 8.0)) == 17
    assert len(walk(ridge, 0.0, 20.0)) == 10
    assert len(walk(ridge, 1.5, 8.0)) == 10


def under_leaves(paint):
    """The road's strip, what is dark on it as uneven as trees are."""
    road, photo = the_road(), Drawn(paint)
    leaves = gaussian_filter(np.random.default_rng(3).normal(0, 1, photo.picture.shape), 2)  # tufts of a metre
    leaves *= 14 / leaves.std()
    photo.picture += np.where(photo.picture < 55, leaves, 0)
    return paint_lines.unroll(road.cl, photo, *road_paint._main_road(road))


def carried(paint, arrow=None):
    """The runs and the hidden paths, m along."""
    strip = under_leaves(paint)
    line, seen = paint_lines.main_centre(strip, lambda p: np.zeros(len(p), bool))
    taken = np.zeros(len(strip), bool)
    if arrow:
        taken[slice(*(int(m / paint_lines.STEP) for m in arrow))] = True
    line, paths = paint_lines.under_trees(strip, line, seen, taken)
    return line, [(p[0, 0], p[-1, 0], np.abs(p[:, 1]).max()) for p, _ in paths]


def a_strip():
    road = the_road()
    return paint_lines.unroll(road.cl, Drawn([]), *road_paint._main_road(road))


def test_runs_are_drawn_to_their_very_ends():
    strip = a_strip()
    line = paint_lines.Line(
        np.zeros(len(strip)), [(100, 267, "solid", 1), (267, 434, "solid", 1), (500, 515, "3/10", 1)]
    )
    solid, more, dash = (p[:, 0] for _, p, *_ in paint_lines.draw(strip, line))
    assert solid[-1] == more[0] and np.isclose(dash[-1] - dash[0], 3.0)


def drawn_aside(track, half=3.5, keeps=(0, 0), asphalt=0.0, solid=None):
    """Where a line read along `track` (m left, by m along) is drawn: (m along, m left) of its painted rows. half: of the
    road, or both of its halves by m along; solid: from m to m, else dashes all along."""
    strip = a_strip()
    at = np.arange(len(strip)) * paint_lines.STEP
    strip.left, strip.right = half(at) if callable(half) else (np.full(len(strip), half),) * 2
    runs = [(a, a + paint_lines.DASH, "3/10", 1) for a in range(10, len(strip) - 20, 65)]
    if solid:
        runs = [(*(int(m / paint_lines.STEP) for m in solid), "solid", 1)]
    kept, seen_middle = (at >= keeps[0]) & (at < keeps[1]), np.full(len(strip), asphalt)
    line = paint_lines.laid(strip, paint_lines.Line(track(at), runs), seen_middle, kept)
    return np.concatenate([p for _, p, *_ in paint_lines.draw(strip, line)]).T


def aside(m, a=0.0, b=LONG):
    """A track m to the left from a to b, on the middle elsewhere."""
    return lambda at: np.where((at >= a) & (at < b), m, 0.0)


def test_a_line_read_about_in_the_middle_is_drawn_on_it_without_swings():
    _, left = drawn_aside(lambda at: 0.3 + 0.3 * np.sin(at / 5))
    assert np.abs(left).max() < 0.05


def test_a_line_painted_beside_the_middle_stays_there():
    along, left = drawn_aside(lambda at: aside(1.2, 150, 250)(at) + 0.2 * np.sin(at / 2), solid=(0, LONG - 5))
    inside = (along > 175) & (along < 225)
    assert np.abs(left[inside] - 1.2).max() < 0.12
    assert np.abs(left[(along < 110) | (along > 290)]).max() < 0.05
    assert np.abs(np.diff(left) / np.diff(along)).max() < 0.12  # no kink where it moves aside


@pytest.mark.parametrize(("m", "long"), [(1.0, 40), (1.2, 30), (1.5, 20)])
def test_a_line_beside_the_middle_for_a_short_way_stays_there(m, long):
    along, left = drawn_aside(aside(m, 200, 200 + long), solid=(0, LONG - 5))
    assert left[np.abs(along - 200 - long / 2) < 3].min() > 0.7 * m


def test_uneven_edges_do_not_move_a_line_painted_beside_the_middle():
    rng = np.random.default_rng(2)
    for _ in range(20):
        rough = [np.interp(np.arange(2000), np.arange(0, 2001, 10), 3.2 + rng.normal(0, 0.15, 201)) for _ in range(2)]
        along, left = drawn_aside(aside(1.05, 150, 210), half=lambda at, r=rough: [x[: len(at)] for x in r])
        assert left[np.abs(along - 180) < 15].min() > 0.7


def test_a_line_with_no_lane_left_beside_it_is_on_a_road_drawn_beside_the_real_one():
    _, left = drawn_aside(aside(1.2), half=2.5)
    assert np.abs(left).max() < 0.05


def test_a_line_in_the_middle_of_the_asphalt_seen_is_on_the_middle_of_the_road_built():
    _, left = drawn_aside(aside(1.2), asphalt=1.0)
    assert np.abs(left).max() < 0.05


@pytest.mark.parametrize("long", [15, 30, 45])
def test_a_line_goes_straight_past_a_bus_stop(long):
    wider = lambda at: (np.where((at > 200) & (at < 200 + long), 6.5, 3.5), np.full(len(at), 3.5))  # noqa: E731
    _, left = drawn_aside(aside(0.0), half=wider, solid=(0, LONG - 5))
    assert np.abs(left).max() < 0.05


@pytest.mark.parametrize(("a", "b", "deep"), [(0, 15, 3.0), (200, 230, -1.5), (LONG - 15, LONG + 5, 3.0)])
def test_a_line_goes_straight_past_a_wide_or_narrow_place_wherever_it_is(a, b, deep):
    odd = lambda at: (np.where((at >= a) & (at < b), 3.5 + deep, 3.5), np.full(len(at), 3.5))  # noqa: E731
    _, left = drawn_aside(aside(0.0), half=odd, solid=(0, LONG - 5))
    assert np.abs(left).max() < 0.05


@pytest.mark.parametrize("row", [205, 1505, 1960])
def test_one_dash_misread_aside_is_drawn_on_the_middle(row):
    strip = a_strip()
    k = np.arange(len(strip))
    rows = [q for q in range(10, len(strip) - 20, 65) if row != 1505 or not 1530 < q < 1900]
    rows = [q for q in rows if abs(q - row) > 40] + [min(rows, key=lambda q: abs(q - row))]
    track = np.where(np.abs(k - rows[-1] - 7) < 30, 1.2, 0.0)
    line = paint_lines.Line(track, [(q, q + paint_lines.DASH, "3/10", 1) for q in sorted(rows)])
    line = paint_lines.laid(strip, line, np.zeros(len(strip)), np.zeros(len(strip), bool))
    assert np.abs((track + line.aside)[rows[-1] : rows[-1] + paint_lines.DASH]).max() < 0.05


def test_a_line_stays_on_the_road_where_the_route_wanders_on_it():
    bow = lambda at: np.where(np.abs(at - 200) < 15, np.cos((at - 200) * np.pi / 30) ** 2, 0.0)  # noqa: E731
    along, left = drawn_aside(bow, half=lambda at: (3.5 + bow(at), 3.5 - bow(at)), solid=(0, LONG - 5))
    assert np.abs(left - bow(along)).max() < 0.25


def test_a_line_keeps_its_place_where_it_meets_an_island():
    along, left = drawn_aside(aside(0.6), keeps=(200, 220))
    assert np.abs(left[(along > 200) & (along < 220)] - 0.6).max() < 0.05
    assert np.abs(left[(along < 150) | (along > 270)]).max() < 0.05


def test_a_line_that_moves_aside_reaches_the_island():
    track = lambda at: np.interp(at, [180, 200], [0, 1.5])  # noqa: E731
    _, left = drawn_aside(track, keeps=(200, 240), solid=(0, 200))
    assert abs(left[-1] - 1.5) < 0.2


def test_a_line_far_away_does_not_move_a_path_under_trees():
    strip = a_strip()
    line = paint_lines.Line(np.where(np.arange(len(strip)) < 500, 1.3, 0.0), [(0, 500, "solid", 1)])
    line = paint_lines.laid(strip, line, np.zeros(len(strip)), np.zeros(len(strip), bool))
    assert np.abs((line.track + line.aside)[1200:]).max() < 0.05


def test_a_straight_line_stays_straight_along_a_long_turning_lane():
    wider = lambda at: (3.5 + 2.5 * np.interp(at, [80, 100, 280, 300], [0, 1, 1, 0]), np.full(len(at), 3.5))  # noqa: E731
    strip = a_strip()
    at = np.arange(len(strip)) * paint_lines.STEP
    strip.left, strip.right = wider(at)
    line = paint_lines.Line(np.zeros(len(at)), [(0, len(at), "solid", 1)])
    line = paint_lines.laid(strip, line, (strip.left - strip.right) / 2, np.zeros(len(at), bool))
    assert np.abs(line.track + line.aside).max() < 0.12


def test_a_line_beside_the_middle_goes_straight_past_a_bus_stop_too():
    left, right = np.full(2000, 3.5), np.full(2000, 3.5)
    left[900:1100] += 3.0
    assert np.abs(paint_lines._middle(left, right)).max() < 0.01


def test_an_island_that_a_line_does_not_go_along_does_not_hold_it():
    _, (island,) = islands_on(hatched)
    rows = np.zeros(2000)
    assert island.beside(rows).sum() > 0 and not island.beside(rows + island.left.max() + 1.1).any()


def test_a_path_under_trees_has_no_kink_where_the_line_is_too_far_to_tell():
    strip = a_strip()
    line = paint_lines.Line(np.full(len(strip), 1.2), [(0, 500, "solid", 1)])
    line = paint_lines.laid(strip, line, np.zeros(len(strip)), np.zeros(len(strip), bool))
    assert np.abs(np.diff(line.track + line.aside)).max() < 0.02  # m from one row to the next


def test_a_line_beside_the_middle_is_not_where_the_road_gets_too_narrow():
    narrower = lambda at: (np.where(at < 200, 3.5, 2.5),) * 2  # noqa: E731
    along, left = drawn_aside(aside(1.2), half=narrower, solid=(0, LONG - 5))
    assert left[along < 170].min() > 1.1 and np.abs(left[along > 230]).max() < 0.05


def test_one_place_beside_the_middle_does_not_keep_the_whole_line_there():
    along, left = drawn_aside(lambda at: 0.7 + aside(0.6, 100, 125)(at), solid=(0, LONG - 5))
    assert left[np.abs(along - 112) < 5].min() > 1.0 and np.abs(left[along > 190]).max() < 0.05


def test_what_is_beside_a_line_moves_by_the_row_it_is_at():
    strip = a_strip()
    points, by = strip.at([500, 1500], [0.2, -0.2]).reshape(1, 2, 2), np.linspace(0, 1, len(strip))
    got = paint_lines.moved(strip, by, points)
    assert got.shape == points.shape and np.allclose(got[0, :, 1] - points[0, :, 1], by[[500, 1500]])


def test_a_side_roads_line_is_drawn_straight_where_its_mapped_road_is_not():
    track = lambda at: np.interp(at, [0, 14], [1.2, 0.0])  # noqa: E731
    at = np.arange(200) * paint_lines.STEP
    line = paint_lines.evened(paint_lines.Line(track(at) + 0.05 * np.sin(3 * at), [(0, 190, "solid", 1)]))
    assert np.abs((line.track + line.aside - track(at))[:190]).max() < 0.15


def swinging(middle):
    """A solid line up to the side road, its paint swinging 0.3 m about `middle`."""
    at = lambda x: middle + 0.3 * np.sin(x * np.pi / 10)  # noqa: E731
    return [(x, x + 0.5, at(x) - 0.07, at(x) + 0.07) for x in np.arange(0, MOUTH - 9, 0.5)]


def test_one_centre_line_goes_up_to_a_stop_line():
    stop = (MOUTH - 9, MOUTH - 8.5, -3.4, -0.1)
    lines, *_ = road_paint.read(the_road(), Drawn([*swinging(0.0), stop]))
    assert of(lines, "stop")
    near = [p for p in of(lines, "centre") if p[:, 0].max() > MOUTH - 25 and p[:, 0].min() < MOUTH - 9]
    assert near and max(np.abs(p[:, 1]).max() for p in near) < 0.05


def test_the_piece_read_with_a_stop_line_is_drawn_on_the_lines_path_where_it_has_none():
    strip, n = a_strip(), 2000
    line = paint_lines.Line(np.full(n, 0.3), [(0, 1000, "solid", 1)], np.full(n, -0.3))
    (piece,) = paint_lines.unpainted(strip, line, np.array([190.0, 0.4]), np.array([220.0, 0.2]))
    assert abs(piece[0, 0] - 200) < 0.3 and abs(piece[-1, 0] - 220) < 0.3 and np.abs(piece[:, 1]).max() < 0.01


def test_the_piece_read_with_a_stop_line_stays_on_one_passage_of_a_road_used_twice():
    strip, n = a_strip(), 1900
    strip.centre = np.vstack([strip.centre[:950], strip.centre[949::-1]])
    strip.normal = strip.normal[:n]
    strip.left = strip.right = np.full(n, 3.5)
    strip.rgb, strip.read = strip.rgb[:n], strip.read[:n]
    ends = np.array([100.0, 0.1]), np.array([112.0, -0.1])
    pieces = paint_lines.unpainted(strip, paint_lines.Line(np.zeros(n), []), *ends)
    assert sum(np.hypot(*np.diff(p, axis=0).T).sum() for p in pieces) < 13


def test_an_arrow_under_trees_moves_with_the_line(monkeypatch):
    real = paint_lines.under_trees

    def under_trees(strip, line, *rest):
        line, hidden = real(strip, line, *rest)
        track = line.track.copy()
        track[600:900] = 0.0
        return paint_lines.Line(track, line.runs), hidden

    arrow = ("arrow", np.array([[[150.0, 0.7], [152.0, 0.7], [151.0, 0.9]]]), (1.0, 0.0), 1)
    monkeypatch.setattr(paint_lines, "under_trees", under_trees)
    monkeypatch.setattr(paint_lines, "arrows", lambda strip, line, crossed: ([arrow], line, np.zeros(len(strip), bool)))
    paint = [(a, a + 3, 0.33, 0.47) for a, *_ in dashes()]
    _, shapes, _ = road_paint.read(the_road(), Drawn(paint))
    assert abs(shapes[0][1][..., 1].mean() - (0.7667 - 0.4)) < 0.15


def test_dashes_painted_a_little_aside_are_read_onto_the_middle():
    paint = [(a, a + 3, 0.23, 0.37) for a, *_ in dashes() if not CROSSING - 4 < a < CROSSING + 4]
    lines, *_ = road_paint.read(the_road(), Drawn(paint))
    centre = of(lines, "centre")
    assert len(centre) > 20 and max(np.abs(p[:, 1]).max() for p in centre) < 0.05


def test_a_dash_begun_before_its_run_is_drawn_from_there(monkeypatch):
    strip = a_strip()
    monkeypatch.setattr(paint_lines, "_dashes_beside", lambda *a: [(1, 2.5, 4.33)])
    line = paint_lines.Line(np.zeros(len(strip)), [(500, 700, "mixed 3/1.3", 1)])
    _, first, *_ = (p[:, 0] - strip.centre[500, 0] for _, p, *_ in paint_lines.draw(strip, line))
    assert np.isclose(first[0], 0) and 0.9 < first[-1] < 1.3


SOLID, TREES = (0, LONG, -0.07, 0.07), (110, 270, -9.0, 9.0, 40)


def test_a_solid_line_goes_on_under_a_long_row_of_trees():
    line, paths = carried([SOLID, TREES])
    assert not paths and sum(b - a for a, b, *_ in line.runs) * paint_lines.STEP > 380


def test_a_line_goes_on_under_trees_untold_when_its_ends_differ():
    _, paths = carried([(0, 111, -0.07, 0.07), *[(a, a + 3, -0.07, 0.07) for a in np.arange(272, 397, 13.0)], TREES])
    assert len(paths) == 1
    a, b, aside = paths[0]
    assert abs(a - 110) < 6 and abs(b - 272) < 14 and aside < 0.3


def test_no_line_goes_on_past_bare_asphalt():
    clearing = [(0, 111, -0.07, 0.07), (110, 170, -9.0, 9.0, 40), (210, 270, -9.0, 9.0, 40)]
    _, paths = carried(clearing)
    assert len(paths) == 1 and paths[0][1] < 180
    assert not carried([(150, 210, -9.0, 9.0, 40)])[1]


def filled(paint, *pieces, taken=(), hidden=(0, 0)):
    """The pieces [(from m, to m, kind)] of a line on this paint, once its holes are filled."""
    strip = under_leaves(paint)
    _, seen = paint_lines.main_centre(strip, lambda p: np.zeros(len(p), bool))
    rows = lambda m: round(m / paint_lines.STEP)  # noqa: E731
    nothing = slice(rows(hidden[0]), rows(hidden[1]))
    seen.paint[nothing], seen.clear[nothing] = 0, False
    other = np.zeros(len(strip), bool)
    for a, b in taken:
        other[rows(a) : rows(b)] = True
    line = paint_lines.Line(np.zeros(len(strip)), [(rows(a), rows(b), kind, 2) for a, b, kind in pieces])
    line = paint_lines.fill_holes(line, seen, other)
    return [(a * paint_lines.STEP, b * paint_lines.STEP, kind) for a, b, kind, _ in line.runs]


def dashes_from(a, b, period, light=()):
    return [(x, x + 3, -0.07, 0.07, *light) for x in np.arange(a, b - 2.9, period)]


def test_a_hole_between_dashes_is_filled_on_their_beat():
    painted = dashes_from(100, 200, 4.33)
    pieces = [(a, b, "3/1.3") for a, b, *_ in painted]
    got = filled(painted, *pieces[:8], *pieces[14:])
    assert len(got) == len(pieces)
    assert all(abs(g[0] - p[0]) < 0.7 for g, p in zip(got, pieces, strict=True))


def test_each_line_goes_on_to_where_the_other_begins():
    painted = [*dashes_from(100, 150, 4.33), (151, 220, -0.07, 0.07)]
    got = filled(painted, (100, 103, "3/1.3"), (200, 220, "solid"))
    solid = [q for q in got if q[2] == "solid"]
    assert abs(solid[0][0] - 151) < 6 and 10 <= len(got) - len(solid) <= 13


def test_dashes_in_a_hole_between_solid_pieces_stay_dashes():
    painted = [(80, 120, -0.07, 0.07), *dashes_from(121.3, 200, 4.33), (201, 240, -0.07, 0.07)]
    got = filled(painted, (80, 110, "solid"), (211, 240, "solid"))
    assert sum(kind == "3/1.3" for *_, kind in got) >= 14
    assert not any(kind == "solid" and a < 150 < b for a, b, kind in got)


def test_a_hole_with_nothing_painted_stays():
    painted = [(80, 120, -0.07, 0.07), (170, 210, -0.07, 0.07)]
    got = filled(painted, (80, 120, "solid"), (170, 210, "solid"))
    assert len(got) == 2 and got[0][1] < 126 and got[1][0] > 164


def test_the_pieces_read_stay_as_they_are():
    painted = [(80, 160, -0.07, 0.07), (240, 300, -0.07, 0.07)]
    read = [(80, 119, "solid"), (119, 158, "solid"), (243, 300, "solid")]
    got = filled(painted, *read)
    assert [q for q in got if any(np.allclose(q[:2], r[:2]) for r in read)] == [
        (*map(float, r[:2]), r[2]) for r in read
    ]


def test_the_own_gap_of_long_dashes_is_no_hole():
    for period, kind in ((13.0, "3/10"), (6.5, "3/3.5")):
        painted = dashes_from(100, 180, period)
        short = [(a + 0.4, b - 0.4, kind) for a, b, *_ in painted]
        assert len(filled(painted, *short)) == len(short)


def test_a_hole_hidden_whole_is_shared_the_same_both_ways():
    there = filled([], (110, 130, "solid"), (170, 173, "3/1.3"), hidden=(130, 170))
    back = filled([], (127, 130, "3/1.3"), (170, 190, "solid"), hidden=(130, 170))
    metres = [sum(b - a for a, b, kind in got if kind == "solid") - 20 for got in (there, back)]
    assert abs(metres[0] - metres[1]) < 3 and 12 < metres[0] < 28


def test_no_solid_piece_goes_over_other_paint_in_a_hole():
    painted = [(100, 160, -0.07, 0.07)]
    got = filled(painted, (100, 120, "solid"), (140, 160, "solid"), taken=[(127, 133)])
    assert not any(a < 133 and b > 127 for a, b, _ in got) and sum(b - a for a, b, _ in got) > 52


def line_at(y, a, b, period):
    return [(x, x + 3, y - 0.07, y + 0.07) for x in np.arange(a, b, period)]


def test_short_dashes_in_a_short_hole_beside_a_solid_piece_stay_dashes():
    paint = [(0, 200, -0.07, 0.07), *line_at(0, 201.3, 300, 4.33)]
    line = filled(paint, (150, 200, "solid"), (222.95, 300, "3/1.3"))
    assert sum(b - a for a, b, kind in line if kind == "solid" and a >= 199) < 5
    assert sum(kind == "3/1.3" for a, _, kind in line if 199 < a < 222) >= 4


def test_short_dashes_between_two_long_ones_are_no_long_ones():
    paint = [*line_at(0, 100, 151, 13.0), *line_at(0, 165, 205, 4.33), *line_at(0, 217, 270, 13.0)]
    line = filled(paint, (100, 155, "3/10"), (217, 270, "3/10"))
    assert sum(kind == "3/1.3" for a, _, kind in line if 160 < a < 206) >= 7
    assert not [a for a, _, kind in line if kind == "3/10" and 168 < a < 201]


def test_a_wider_place_on_a_narrow_wooded_road_gets_no_line():
    strip = under_leaves([SOLID, TREES])
    line, seen = paint_lines.main_centre(strip, lambda p: np.zeros(len(p), bool))
    at = np.arange(len(strip)) * paint_lines.STEP
    seen.asphalt = seen.asphalt & ((at < 120) | (at > 260) | ((at > 180) & (at < 185)))
    got, paths = paint_lines.under_trees(strip, line, seen, np.zeros(len(strip), bool))
    inside = [q for q in got.runs if 130 < q[0] * paint_lines.STEP and q[1] * paint_lines.STEP < 250]
    assert not inside and not [p for p, _ in paths if 130 < p[0, 0] and p[-1, 0] < 250]


def go_on(starts, b, kind="3/1.3"):
    light = np.zeros(b + 40)
    for u in starts:
        light[u : u + paint_lines.DASH] = 0.2
    n = len(light)
    return paint_lines._go_on(light, np.ones(n, bool), np.zeros(n, bool), 20, b, kind, 15, True)


def test_a_dash_seen_takes_the_place_of_the_bare_one_it_overlaps():
    parts = go_on([70, 92, 113, 135], 160)
    assert all(q[1] <= r[0] for q, r in zip(parts, parts[1:], strict=False) if min(q[2], r[2]) < r[2])
    assert sum(q[2] > 0 for q in parts) >= 3


def test_the_last_dash_before_the_line_read_again_is_kept_after_a_bare_place():
    parts = go_on([26, 91], 107)
    assert parts[-1][2] > 0 and abs(parts[-1][0] - 91) <= 2


def test_an_arrow_in_the_gap_does_not_hide_a_long_dash():
    light, taken = np.zeros(300), np.zeros(300, bool)
    light[70:85] = light[135:150] = 0.2
    light[90:130], taken[90:130] = 0.3, True
    parts = paint_lines._go_on(light, np.ones(300, bool), taken, 20, 200, "3/10", 15)
    assert [q[0] for q in parts if q[2] > 0] == [70, 135]


def test_the_wide_part_of_a_hole_is_filled_where_the_rest_is_too_narrow(monkeypatch):
    was = paint_lines.main_centre

    def narrow(strip, on_crossing):
        line, seen = was(strip, on_crossing)
        at = np.arange(len(strip)) * paint_lines.STEP
        seen.asphalt = seen.asphalt & ((at < 150) | (at > 200) | ((at > 170) & (at < 174)))
        return line, seen

    monkeypatch.setattr(paint_lines, "main_centre", narrow)
    got = filled([(100, 230, -0.07, 0.07)], (100, 130, "solid"), (205, 230, "solid"))
    assert sum(b - a for a, b, _ in got if a >= 130 and b <= 151) > 18
    assert not [q for q in got if q[0] < 172 < q[1]]


def test_a_faint_spot_off_the_beat_before_the_lines_next_piece_is_no_dash():
    light = np.zeros(200)
    light[95:110] = 0.05
    parts = paint_lines._go_on(light, np.ones(200, bool), np.zeros(200, bool), 20, 124, "3/1.3", 15, True)
    assert not [q for q in parts if q[2] > 0]


def test_a_mixed_piece_shorter_than_its_dashes_takes_its_neighbours_side():
    paint = [(2, 398, -0.17, -0.07)] + [(a, a + 3, 0.07, 0.17) for a in range(4, 390, 13)]
    strip = paint_lines.unroll(the_road().cl, Drawn(paint), *road_paint._main_road(the_road()))
    runs = [(500, 695, "mixed 3/10", 1), (700, 707, "mixed 3/10", 1)]
    sides = [side for side, *_ in paint_lines._dashes_beside(strip, np.zeros(len(strip)), runs)]
    assert sides == [1, 1]


def test_a_line_before_a_stop_line_on_the_stage_is_its_centre_line(monkeypatch):
    stubs = [(np.array([90.0, 0.2]), np.array([98.0, 0.2]), 2), (np.array([MOUTH, 8.0]), np.array([MOUTH, 14.0]), 2)]
    monkeypatch.setattr(road_paint, "_bars", lambda *_: ([], stubs))
    lines, *_ = road_paint.read(the_road(), Drawn([]))
    assert {(k, round(p[0, 0])) for k, p, *_ in lines} >= {("centre", 90), ("side centre", int(MOUTH))}


def painted_over(shape):
    """The road's strip with white where shape(m along, m left) is."""
    road, photo = the_road(), Drawn([])
    x = photo.x0 + (np.arange(photo.picture.shape[1] * 4) + 0.5) * road_photos.RES / 4
    y = photo.y1 - (np.arange(photo.picture.shape[0] * 4) + 0.5) * road_photos.RES / 4
    white = gaussian_filter(np.where(shape(x[None], y[:, None]), 1.0, 0.0), 2)
    share = white.reshape(len(y) // 4, 4, -1, 4).mean((1, 3))
    photo.picture = photo.picture + share * (215 - photo.picture)
    return paint_lines.unroll(road.cl, photo, *road_paint._main_road(road))


def islands_on(shape):
    strip = painted_over(shape)
    return strip, paint_islands.along(strip, np.zeros(len(strip), bool))


def hatched(x, y, outline=True, band=0.8):
    """An island 40 m long that opens from a line to 3 m, its bands every 3 m, and a full end."""
    half = np.clip((x - 200) / 40 * 1.5, 0, 1.5)
    inside = (x > 200) & (x < 240) & (np.abs(y) < half)
    return inside & (((x + y) % 3.0 < band) | (x > 236) | (outline & (np.abs(y) > half - 0.25)))


def test_a_hatched_island_is_read_band_by_band():
    strip, (island,) = islands_on(hatched)
    assert abs(island.slant + 1) < 0.15 and 7 <= len(island.bands) <= 12
    assert np.allclose(np.diff([t for t, _ in island.bands]), 3.0, atol=0.4)
    lines, shapes = paint_islands.draw(strip, island, np.zeros(len(strip), bool))
    points = np.concatenate([p for _, p, *_ in lines])
    assert points[:, 0].min() > 195 and points[:, 0].max() < 243 and np.abs(points[:, 1]).max() < 1.7
    assert any(tri.reshape(-1, 2)[:, 0].max() > 238 for _, tri, *_ in shapes)


def test_an_island_without_outlines_gets_none():
    strip, (island,) = islands_on(lambda x, y: hatched(x, y, outline=False, band=1.5))
    long = [p for _, p, *_ in paint_islands.draw(strip, island, np.zeros(len(strip), bool))[0] if np.ptp(p[:, 0]) > 6]
    assert len(island.bands) >= 6 and not long


def test_a_wedge_is_an_island_and_a_line_a_car_or_a_crossing_is_none():
    count = lambda shape: len(islands_on(shape)[1])  # noqa: E731
    assert count(lambda x, y: (x > 200) & (x < 210) & (np.abs(y) < (x - 200) / 10)) == 1
    assert count(lambda x, y: (x > 0) & (np.abs(y) < 0.1)) == 0
    assert count(lambda x, y: (x > 200) & (x < 204.5) & (np.abs(y - 1.5) < 0.9)) == 0
    assert count(lambda x, y: (x > 200) & (x < 203) & (np.abs(y) < 3.4) & (y % 1.0 < 0.5)) == 0


def test_the_centre_line_stops_at_an_island():
    strip, (island,) = islands_on(hatched)
    on = np.flatnonzero(island.holds(np.zeros(len(strip)))) * paint_lines.STEP
    assert on.min() > 195 and on.max() < 243 and not island.holds(np.full(len(strip), 3.5)).any()


def test_only_the_part_of_a_line_on_an_island_goes():
    on = np.zeros(400, bool)
    on[150:220] = True
    runs = [(100, 300, "solid", 1), (145, 160, "3/1.3", 2), (310, 325, "3/1.3", 2)]
    assert paint_lines.off_rows(runs, on) == [(100, 150, "solid", 1), (220, 300, "solid", 1), (310, 325, "3/1.3", 2)]
    mixed = [(q[0], q[2]) for q in paint_lines.off_rows([(100, 420, "mixed 3/10", 1)], np.r_[on, on[:50] & False])]
    assert mixed == [(100, "solid"), (220, "mixed 3/10")]


def test_an_islands_paint_is_no_stop_line(monkeypatch):
    strip, (island,) = islands_on(hatched)
    on = np.array([[230.0, 0.0], [230, 3], [190, 0], [245, 0]])
    assert island.covers(strip, on).tolist() == [True, False, False, False]
    ends = lambda x: {"a": np.array([x, -1.0]), "b": np.array([x, 1.0]), "middle": np.array([x, 0.0])}  # noqa: E731
    bars = [SimpleNamespace(**ends(x), arm=(0.0, 0)) for x in (230, 260)]
    monkeypatch.setattr(road_paint.paint_junctions, "candidates", lambda *_: [])
    monkeypatch.setattr(road_paint.paint_junctions, "across_arms", lambda *_: (bars, []))
    monkeypatch.setattr(road_paint.paint_junctions, "believed", lambda *_: True)
    monkeypatch.setattr(road_paint.paint_junctions, "set_traffic", lambda *_: None)
    arm = SimpleNamespace(line=np.array([[245.0, 0.0]]))
    j, picture = SimpleNamespace(at=np.array([245.0, 0.0]), arms=[arm]), np.zeros((400, 400))
    got, _ = road_paint._bars(
        [j], [(picture,) * 3], None, None, [], np.zeros((1, 2)), lambda p: island.covers(strip, p)
    )
    assert [b.middle[0] for b in got] == [260]


def test_the_rules_centre_line_does_not_go_through_an_island():
    x = np.arange(0, 101, 1.0)
    line = lambda y, k=slice(None): np.column_stack([x, np.full(len(x), y)])[k]  # noqa: E731
    read = rm.Marks([("island", line(y, slice(40, 61)), 0.15, 2) for y in (1.4, -1.4)])
    got = rm.chosen(read, rm.Marks([("centre", line(0), 0.12, 1)]), RoadLinesConfig(centre="solid")).lines
    ends = sorted((p[0, 0], p[-1, 0]) for kind, p, *_ in got if kind == "centre")
    assert len(ends) == 2 and 37 <= ends[0][1] < 40 and 60 < ends[1][0] <= 63


def test_a_wedge_ends_where_its_paint_does_and_leaves_other_paint_alone():
    strip, (island,) = islands_on(lambda x, y: (x > 200) & (x < 210) & (np.abs(y) < 0.3 + (x - 200) / 12))
    taken = np.zeros(len(strip), bool)
    whole = paint_islands.draw(strip, island, taken)[1][0][1].reshape(-1, 2)
    assert abs(whole[:, 0].min() - 200) < 0.5 and abs(whole[:, 0].max() - 210) < 0.5
    taken[1030:] = True
    assert paint_islands.draw(strip, island, taken)[1][0][1].reshape(-1, 2)[:, 0].max() < 206.1


def test_a_nose_wider_than_half_the_road_is_painted_all_over():
    def shape(x, y):
        half = np.clip((x - 200) / 8, 0, 2.5)
        outline = np.abs(y) > half - 0.25
        return (x > 200) & (x < 232) & (np.abs(y) < half) & (((x + y) % 3.0 < 0.8) | (x > 226) | outline)

    _, (island,) = islands_on(shape)
    assert 5 < island.full.sum() * paint_lines.STEP < 7


def test_an_islands_tip_at_a_crossing_is_no_arrow():
    stem = [(200, 204, -0.1, 0.1), (204, 206, -0.45, 0.45)]
    road = the_road()
    strip = paint_lines.unroll(road.cl, Drawn(stem), *road_paint._main_road(road))
    line = paint_lines.Line(np.zeros(len(strip)), [(700, 980, "solid", 1)])
    crossed = np.zeros(len(strip), bool)
    assert len(paint_lines.arrows(strip, line, crossed)[0]) == 1
    crossed[1031:1050] = True
    assert not paint_lines.arrows(strip, line, crossed)[0]


@pytest.mark.parametrize(("second", "expected"), [(None, 0), (245, 2), (300, 1)])
def test_an_arrow_with_a_blurred_stem_is_told_by_another_in_its_row(second, expected):
    blurred = [(200, 204, -0.25, 0.25), (204, 206, -0.55, 0.55)]
    sure = [(second, second + 4, -0.1, 0.1), (second + 4, second + 6, -0.45, 0.45)] if second else []
    road = the_road()
    strip = paint_lines.unroll(road.cl, Drawn(blurred + sure), *road_paint._main_road(road))
    line = paint_lines.Line(np.zeros(len(strip)), [(a, a + 200, "solid", 1) for a in range(700, 1900, 200)])
    shapes, line, _ = paint_lines.arrows(strip, line, np.zeros(len(strip), bool))
    assert len(shapes) == expected


def test_a_hole_is_not_filled_over_other_paint():
    painted = dashes_from(100, 160, 4.33)
    got = filled(painted, (100, 103, "3/1.3"), (156, 159, "3/1.3"), taken=[(125, 132)])
    assert len(got) >= 10 and not any(a < 132 and b > 125 for a, b, _ in got)


def test_shade_alone_is_no_proof_of_a_line():
    shade = lambda a, b: (a, b, -9.0, 9.0, 40)  # noqa: E731
    long_dashes = [(a, a + 3, -0.07, 0.07) for a in np.arange(2, LONG - 3, 13.0)]
    patches = [shade(a + 5, a + 9) for a in np.arange(2, LONG - 3, 13.0)]
    assert not carried(long_dashes + patches)[1]
    dark_asphalt = [(0, 111, -0.07, 0.07), (112, LONG, -3.5, 3.5, 75)]
    line, paths = carried(dark_asphalt)
    assert not paths and max(b for _, b, *_ in line.runs) * paint_lines.STEP < 135
    ends_apart = [
        (0, 111, -0.07, 0.07),
        (200, LONG, -0.07, 0.07),
        *(shade(a, a + 4) for a in (118, 135, 152, 169, 186)),
    ]
    line, paths = carried(ends_apart)
    assert not paths and not any(a < 700 and b > 900 for a, b, *_ in line.runs)


def test_no_line_goes_over_an_arrow():
    mixed = [(0, 111, -0.07, 0.07), *[(a, a + 3, -0.07, 0.07) for a in np.arange(272, 397, 13.0)], TREES]
    _, paths = carried(mixed, arrow=(180, 186))
    assert [b <= 180.5 or a >= 185.5 for a, b, _ in paths] == [True, True]
    line, paths = carried([SOLID, TREES], arrow=(180, 186))
    inside = [(a * paint_lines.STEP, b * paint_lines.STEP) for a, b, *_ in line.runs if 550 < a < b < 1400]
    assert not paths and len(inside) == 2 and inside[0][1] <= 180.5 and inside[1][0] >= 185.5


def test_no_line_read_shows_in_the_long_gaps_of_the_rules_dashes():
    dash = lambda a: ("centre", np.column_stack([np.linspace(a, a + 3, 4), np.zeros(4)]), 0.12, 1)  # noqa: E731
    x = np.arange(0, 100, 1.0)
    read = rm.Marks([("centre", np.column_stack([x, np.full(len(x), 0.5)]), 0.12, 3)])
    got = rm.chosen(read, rm.Marks([dash(a) for a in (0, 33, 66, 99)]), RoadLinesConfig(centre="dashed", gap_m=30))
    assert len(got.lines) == 4


def test_the_rules_centre_line_takes_the_path_hidden_under_trees():
    x = np.arange(0, 101, 1.0)
    line = lambda y: np.column_stack([x, np.full(len(x), y)])  # noqa: E731
    read = rm.Marks([("centre", line(0.8)[:31], 0.12, 3)], hidden=[(line(0.8)[30:71], 3)])
    rules = rm.Marks([("centre", line(0), 0.12, 1), ("edge", line(3), 0.12, 1)])
    got = rm.chosen(read, rules, RoadLinesConfig()).lines
    assert [(k, wear) for k, _, _, wear in got] == [("centre", 3), ("centre", 3)]
    assert np.allclose(got[1][1][:, 1], 0.8) and 30 <= got[1][1][0, 0] <= 32 and 68 <= got[1][1][-1, 0] <= 70
    assert not rm.chosen(read, rules, RoadLinesConfig(centre="none")).lines


@pytest.mark.parametrize("side", [1, -1])
def test_a_mixed_line_has_its_dashes_on_their_own_side(side):
    solid, dashed = -0.12 * side, 0.12 * side
    paint = [(2, LONG - 2, solid - 0.05, solid + 0.05)]
    paint += [(a, a + 3, dashed - 0.05, dashed + 0.05) for a in range(4, 390, 13)]
    road = the_road()
    strip = paint_lines.unroll(road.cl, Drawn(paint), *road_paint._main_road(road))
    runs = [(a, a + 195, "mixed 3/10", 1) for a in range(100, 1500, 195)]
    drawn = paint_lines.draw(strip, paint_lines.Line(np.zeros(len(strip)), runs))
    short, long = ([p for _, p, *_ in drawn if (np.ptp(p[:, 0]) < 4) == want] for want in (True, False))
    assert len(short) > 20 and len(long) == len(runs)
    assert all(p[:, 1].mean() * side > 0.1 for p in short) and all(p[:, 1].mean() * side < -0.1 for p in long)
    starts = np.array([p[0, 0] for p in short if np.ptp(p[:, 0]) > 2.8])
    assert np.abs((starts - 4 + 6.5) % 13 - 6.5).max() < 0.7


def test_the_dashes_change_sides_past_a_solid_stretch():
    paint = [(2, 198, -0.17, -0.07), (198, 398, 0.07, 0.17)]
    paint += [(a, a + 3, 0.07, 0.17) for a in range(4, 180, 13)] + [
        (a, a + 3, -0.17, -0.07) for a in range(212, 390, 13)
    ]
    road = the_road()
    strip = paint_lines.unroll(road.cl, Drawn(paint), *road_paint._main_road(road))
    side = lambda *runs: [s for s, *_ in paint_lines._dashes_beside(strip, np.zeros(len(strip)), list(runs))]  # noqa: E731
    kind = "mixed 3/10"
    assert side((700, 895, kind, 1), (895, 1060, "solid", 1), (1060, 1255, kind, 1)) == [1, -1]
    assert side((700, 895, kind, 1), (1060, 1255, kind, 1)) == [1, -1]


def test_a_short_solid_piece_does_not_part_a_mixed_line():
    paint = [(2, 398, 0.07, 0.17)] + [(a, a + 3, -0.17, -0.07) for a in range(4, 150, 13)]
    road = the_road()
    strip = paint_lines.unroll(road.cl, Drawn(paint), *road_paint._main_road(road))
    strip.rgb[700:] = 110  # nothing tells the second one's side but the first
    kind = "mixed 3/10"
    for solid, sides in ((75, [-1, -1]), (150, [-1, 1])):
        end = 695 + solid
        runs = [(500, 695, kind, 1), (695, end, "solid", 1), (end, end + 195, kind, 1)]
        assert [s for s, *_ in paint_lines._dashes_beside(strip, np.zeros(len(strip)), runs)] == sides


def test_a_run_just_as_long_as_a_dash_may_be_alone():
    assert paint_lines._side_runs([(100, 126)], np.zeros(300)) == [(100, 126, "?")]


def test_lines_are_read_only_where_the_photos_are_sharp_enough(stage, monkeypatch):
    assert road_photos.wanted(stage)
    for res in (0.0, 0.4, 10.0):
        monkeypatch.setattr(stage.source, "info", SimpleNamespace(id="ign_bdortho", res=res))
        assert not road_photos.wanted(stage)
    monkeypatch.setattr(stage.source, "info", SimpleNamespace(id="another_country", res=0.2))
    assert not road_photos.wanted(stage)
    monkeypatch.setattr(stage.source, "info", SimpleNamespace(id="ign_bdortho_re", res=0.2))
    assert road_photos.wanted(stage)
    stage.config.road_lines = RoadLinesConfig(from_photos=False)
    assert not road_photos.wanted(stage)


def test_lines_are_said_to_be_read_only_where_they_are():
    france, reunion, swiss, usa = [(2.3, 47.8), (2.4, 47.9)], [(55.5, -21.1)], [(8.2, 46.9)], [(-105.0, 39.0)]
    assert road_photos.served(france) and road_photos.served(reunion)
    assert not road_photos.served(swiss) and not road_photos.served(usa) and not road_photos.served([])


class Painted:
    """A photo of asphalt with paint: [(x0, x1, y0, y1, brightness)]."""

    def __init__(self, *boxes):
        self.boxes = boxes

    def white(self, p):
        out = np.full(p.shape[:-1], 90.0)
        for x0, x1, y0, y1, bright in self.boxes:
            out[(p[..., 0] >= x0) & (p[..., 0] <= x1) & (p[..., 1] >= y0) & (p[..., 1] <= y1)] = bright
        return out


def a_bar(x0, x1, beat=0.0):
    """One along y = 0, whose traffic comes from below, its lane at x > 0."""
    bar = Bar(np.array([x0, 0.0]), np.array([x1, 0.0]), 60, 60, 90, 0, 0, beat, 1.0, [])
    bar.out = -1.0
    return bar


def joined(bar, *lines, photos=None, blocked=lambda q: np.zeros(len(q), bool), kind="centre"):
    lines = [(kind, np.array(p, float), 0.12, 1) for p in lines]
    given = list(lines)
    got = paint_junctions.join(bar, lines, blocked, photos or Painted((-9, 9, -0.25, 0.25, 180)))
    assert all(x is y for x, y in zip(lines, given, strict=True))
    return [p for _, p, *_ in got]


@pytest.mark.parametrize("beat", [0.0, 0.4])
@pytest.mark.parametrize("ends", [-3.0, -0.25, 1.5])
@pytest.mark.parametrize("x", [-0.6, 0.0, 0.7])
@pytest.mark.parametrize("turned", [False, True])
def test_the_centre_line_and_the_stop_line_make_a_corner(beat, ends, x, turned):
    bar = a_bar(0.0, 5.0, beat)
    line = [(x, -12), (x, ends)]
    (p,) = joined(bar, line[::-1] if turned else line)
    assert np.allclose(p[0 if turned else -1], (x, -0.25), atol=0.01)
    assert np.allclose(bar.a, (x - 0.06, 0), atol=0.01) and np.allclose(bar.b, (5, 0))
    marks = paint_junctions.draw(bar, Painted((-9, 9, -0.25, 0.25, 180)))
    assert np.allclose(marks[0][1][0], bar.a, atol=0.01)


@pytest.mark.parametrize("slant", [-0.8, 0.8])
def test_a_slanting_centre_line_makes_a_corner_without_a_notch(slant):
    bar = a_bar(0.0, 5.0)
    (p,) = joined(bar, [(-10 * slant, -10.25), (-slant, -1.25)])
    d = np.array([slant, 1.0]) / np.hypot(slant, 1)
    sides = [p[-1] + s * 0.06 * np.array([-d[1], d[0]]) for s in (-1, 1)]
    assert min(q[1] for q in sides) == pytest.approx(-0.25, abs=0.01)
    assert bar.a[0] == pytest.approx(-0.06 * np.hypot(slant, 1), abs=0.01)


def test_a_give_way_line_has_a_block_in_the_corner_at_its_other_end_too():
    bar = a_bar(-5.0, 0.0, beat=0.4)
    joined(bar, [(0.3, -12), (0.3, -1)])
    marks = paint_junctions.draw(bar, Painted((-9, 9, -0.25, 0.25, 180)))
    assert np.allclose(marks[-1][1][1], (0.36, 0), atol=0.01)


@pytest.mark.parametrize(("faint", "start"), [(120, -0.06), (180, -5.0)])
def test_a_stop_line_read_on_over_the_roads_edge_ends_at_the_centre_line(faint, start):
    bar = a_bar(-5.0, 5.0)
    joined(bar, [(0, -12), (0, -1)], photos=Painted((0, 9, -0.25, 0.25, 180), (-9, 0, -0.25, 0.25, faint)))
    assert bar.a[0] == pytest.approx(start, abs=0.01) and bar.b[0] == 5


@pytest.mark.parametrize("beat", [0.0, 0.4])
def test_a_worn_stop_line_across_a_one_way_road_stays_whole(beat):
    bar = a_bar(-4.0, 4.0, beat)
    worn = Painted((0, 9, -0.25, 0.25, 180), (-9, 0, -0.25, 0.25, 155))
    joined(bar, [(0, -12), (0, -1)], photos=worn)
    assert (bar.a[0], bar.b[0]) == (-4, 4)
    joined(bar, photos=worn)
    assert (bar.a[0], bar.b[0]) == (-4, 4)


@pytest.mark.parametrize(("oneway", "starts"), [("yes", -5.0), ("-1", -5.0), ("no", -0.06), (None, -0.06)])
def test_a_line_between_two_lanes_of_a_one_way_road_does_not_cut_the_stop_line(oneway, starts):
    bar = a_bar(-5.0, 5.0)
    bar.arm = (0.0, 0)
    arm = SimpleNamespace(
        route=True, line=np.array([(0.0, 3.0), (0.0, -30.0)]), way={"oneway": oneway} if oneway else {}
    )
    paint_junctions.set_traffic(bar, SimpleNamespace(arms=[arm]))
    assert bar.out == -1
    joined(bar, [(0, -12), (0, -1)], photos=Painted((0, 9, -0.25, 0.25, 180), (-9, 0, -0.25, 0.25, 110)))
    assert bar.a[0] == pytest.approx(starts, abs=0.01)


def test_every_centre_line_ends_at_the_stop_line():
    paths = joined(a_bar(0.0, 5.0), [(0, -12), (0, -0.3)], [(0.1, -8), (0.1, 1.5)])
    assert all(p[-1][1] == pytest.approx(-0.25, abs=0.01) for p in paths)


def test_a_line_that_does_not_lead_to_the_stop_line_stays():
    along, far, through = [(-9, -2), (9, -2)], [(0, -12), (0, -4)], [(0, -12), (0, 12)]
    bar = a_bar(0.0, 5.0)
    for path in (along, far, through):
        assert np.allclose(joined(bar, path)[0], path)
    assert np.allclose(joined(bar, [(0, -12), (0, -2)], blocked=lambda q: q[:, 1] > -1.5)[0], [(0, -12), (0, -2)])
    assert np.allclose(bar.a, (0, 0))


def test_a_faint_last_dash_is_kept_before_a_piece_of_another_beat():
    light = np.zeros(200)
    light[95:110] = 0.05
    parts = paint_lines._go_on(light, np.ones(200, bool), np.zeros(200, bool), 20, 124, "3/1.3", 15, False)
    assert [q[0] for q in parts if q[2] > 0] == [95]


def test_a_line_cut_in_windows_is_measured_whole_beside_an_island():
    on = np.zeros(1000, bool)
    on[395:420] = True
    runs = [(0, 195, "mixed 3/10", 1), (195, 400, "mixed 3/10", 1), (400, 590, "mixed 3/10", 1)]
    got = paint_lines.off_rows(runs, on)
    assert [(q[0], q[1], q[2]) for q in got] == [
        (0, 195, "mixed 3/10"),
        (195, 395, "mixed 3/10"),
        (420, 590, "solid"),
    ]
    runs = [(0, 195, "mixed 3/10", 1), (195, 250, "mixed 3/10", 1)]
    on[:] = False
    on[245:250] = True
    assert paint_lines.off_rows(runs, on)[1][:3] == (195, 245, "mixed 3/10")


def test_a_short_solid_piece_beside_an_island_stays_where_the_line_goes_on_mixed():
    on = np.zeros(400, bool)
    on[:70] = True
    got = paint_lines.off_rows([(0, 100, "solid", 1), (100, 300, "mixed 3/10", 1)], on)
    assert got == [(70, 100, "solid", 1), (100, 300, "mixed 3/10", 1)]


@pytest.mark.parametrize("wide_from", [205, 178, 172])
def test_wide_places_on_a_narrow_road_do_not_make_room_for_a_line(monkeypatch, wide_from):
    was = paint_lines.main_centre

    def narrow(strip, on_crossing):
        line, seen = was(strip, on_crossing)
        at = np.arange(len(strip)) * paint_lines.STEP
        wide = (at < 130) | (at > wide_from) | ((at > 138) & (at < 142)) | ((at > 151) & (at < 156))
        seen.asphalt = seen.asphalt & wide
        return line, seen

    monkeypatch.setattr(paint_lines, "main_centre", narrow)
    got = filled([(100, 230, -0.07, 0.07)], (100, 130, "solid"), (205, 230, "solid"))
    assert not [q for q in got if q[1] > 132 and q[0] < wide_from - 2]


def test_a_short_end_of_line_left_beyond_an_island_goes():
    on = np.zeros(400, bool)
    on[120:300] = True
    assert paint_lines.off_rows([(110, 320, "solid", 1)], on) == []
    assert paint_lines.off_rows([(110, 345, "solid", 1)], on) == [(300, 345, "solid", 1)]


def test_two_wide_places_close_together_on_a_narrow_road_get_no_line(monkeypatch):
    was = paint_lines.main_centre

    def narrow(strip, on_crossing):
        line, seen = was(strip, on_crossing)
        at = np.arange(len(strip)) * paint_lines.STEP
        wide = (at < 130) | (at > 230) | ((at > 165) & (at < 175)) | ((at > 184) & (at < 194))
        seen.asphalt = seen.asphalt & wide
        return line, seen

    monkeypatch.setattr(paint_lines, "main_centre", narrow)
    got = filled([(100, 260, -0.07, 0.07)], (100, 130, "solid"), (230, 260, "solid"))
    assert not [q for q in got if q[1] > 132 and q[0] < 228]


def test_a_stretch_mostly_too_narrow_stops_a_line_in_a_hole(monkeypatch):
    was = paint_lines.main_centre

    def narrow(strip, on_crossing):
        line, seen = was(strip, on_crossing)
        at = np.arange(len(strip)) * paint_lines.STEP
        for a in (150, 155.6, 161.2):
            seen.asphalt = seen.asphalt & ~((at > a) & (at < a + 2.8))
        return line, seen

    monkeypatch.setattr(paint_lines, "main_centre", narrow)
    got = filled([(100, 230, -0.07, 0.07)], (100, 130, "solid"), (200, 230, "solid"))
    assert not [q for q in got if q[0] < 157 and q[1] > 155]


def test_a_width_that_flickers_does_not_stop_a_line(monkeypatch):
    was = paint_lines.main_centre

    def flickering(strip, on_crossing):
        line, seen = was(strip, on_crossing)
        at = np.arange(len(strip)) * paint_lines.STEP
        for a in np.arange(146, 164, 3.4):
            seen.asphalt = seen.asphalt & ~((at > a) & (at < a + 0.8))
        return line, seen

    monkeypatch.setattr(paint_lines, "main_centre", flickering)
    got = filled([(100, 230, -0.07, 0.07)], (100, 130, "solid"), (180, 230, "solid"))
    assert any(q[0] < 146 and q[1] > 164 for q in got)


def test_a_narrow_place_with_a_wide_speck_in_it_stops_a_line_in_a_hole(monkeypatch):
    was = paint_lines.main_centre

    def narrow(strip, on_crossing):
        line, seen = was(strip, on_crossing)
        at = np.arange(len(strip)) * paint_lines.STEP
        seen.asphalt = seen.asphalt & ~(((at > 146) & (at < 154.6)) | ((at > 155) & (at < 163.6)))
        return line, seen

    monkeypatch.setattr(paint_lines, "main_centre", narrow)
    got = filled([(100, 230, -0.07, 0.07)], (100, 130, "solid"), (205, 230, "solid"))
    assert not [q for q in got if q[0] < 160 and q[1] > 149]


FLICKER = tuple((a, a + 1) for a in (150, 153.5, 157, 160.5))


@pytest.mark.parametrize("dips", [((144, 150), (160, 165)), ((144, 153), (158, 166)), FLICKER])
def test_a_short_narrow_place_does_not_stop_a_line_in_a_hole(monkeypatch, dips):
    was = paint_lines.main_centre

    def narrow(strip, on_crossing):
        line, seen = was(strip, on_crossing)
        at = np.arange(len(strip)) * paint_lines.STEP
        for a, b in dips:
            seen.asphalt = seen.asphalt & ~((at > a) & (at < b))
        return line, seen

    monkeypatch.setattr(paint_lines, "main_centre", narrow)
    got = filled([(100, 230, -0.07, 0.07)], (100, 130, "solid"), (180, 230, "solid"))
    rows = np.zeros(2000, bool)
    for a, b, _ in got:
        rows[int(a / paint_lines.STEP) : int(b / paint_lines.STEP) + 1] = True
    assert rows[int(131 / paint_lines.STEP) : int(179 / paint_lines.STEP)].all()


def test_the_rules_centre_line_goes_through_no_wide_island_and_past_one_beside_it():
    x = np.arange(0, 101, 1.0)
    line = lambda y, k=slice(None): np.column_stack([x, np.full(len(x), y)])[k]  # noqa: E731

    def left(*sides):
        bands = [np.array([(x, sides[0]), (x, sides[-1])], float) for x in (40, 45, 50, 55, 60) if len(sides) == 2]
        read = rm.Marks([("island", p, 0.15, 2) for p in [line(y, slice(40, 61)) for y in sides] + bands])
        got = rm.chosen(read, rm.Marks([("centre", line(0), 0.12, 1)]), RoadLinesConfig(centre="solid")).lines
        return [(p[0, 0], p[-1, 0]) for kind, p, *_ in got if kind == "centre"]

    assert len(left(3.0, -3.0)) == 2
    assert left(1.5, 4.0) == [(0, 100)]


def test_a_sun_patch_on_a_shaded_road_is_no_island():
    strip = painted_over(lambda x, y: np.zeros(np.broadcast(x, y).shape, bool))
    at = np.arange(len(strip)) * paint_lines.STEP
    strip.rgb = strip.rgb * 0 + 60.0
    sun = (at > 200) & (at < 214)
    strip.rgb[np.ix_(sun, np.abs(paint_lines.OFF + 1) < 2.4)] = 120.0
    assert paint_islands.along(strip, np.zeros(len(strip), bool)) == []


def test_both_strokes_of_a_mixed_line_end_at_the_stop_line():
    bar = a_bar(0.0, 5.0)
    paths = joined(bar, [(-0.12, -20), (-0.12, -1.75)], [(0.12, -5), (0.12, -1.75)])
    assert all(p[-1][1] == pytest.approx(-0.25, abs=0.01) for p in paths)
    assert bar.a[0] == pytest.approx(-0.18, abs=0.01)


def test_only_the_end_of_a_winding_line_is_cut_at_the_stop_line():
    path = [(0, 1), (0, -20), (-10, -20), (-20, 4), (-40, 4), (-60, -30)]
    (p,) = joined(a_bar(0.0, 5.0), path[::-1])
    assert np.allclose(p[:-1], path[:0:-1]) and np.allclose(p[-1], (0, -0.25), atol=0.01)


def test_a_dash_over_the_stop_line_ends_there():
    dash, last = [(0, -5), (0, -2)], [(0, -0.65), (0, 2.35)]
    bar = a_bar(0.0, 5.0)
    got = joined(bar, dash, last)
    assert bar.a[0] == pytest.approx(-0.06, abs=0.01)
    assert np.allclose(got[0], dash) and np.allclose(got[1], [(0, -0.65), (0, -0.25)], atol=0.05)


def test_a_dash_that_only_starts_before_the_stop_line_still_makes_the_corner():
    bar = a_bar(0.0, 5.0)
    assert not joined(bar, [(0.3, -0.45), (0.3, 2.55)]) and bar.a[0] == pytest.approx(0.24, abs=0.01)


@pytest.mark.parametrize("starts", [-0.35, -0.65])
def test_a_line_is_carried_on_behind_a_dash_that_hardly_starts_before_the_stop_line(starts):
    bar = a_bar(0.0, 5.0)
    got = joined(bar, [(-0.12, -20), (-0.12, -0.55)], [(0.12, starts), (0.12, starts + 3)])
    assert all(p[-1][1] == pytest.approx(-0.25, abs=0.01) for p in got)
    assert bar.a[0] == pytest.approx(-0.18, abs=0.01)


def test_the_line_nearest_to_the_stop_line_makes_the_corner():
    bar = a_bar(0.0, 5.0)
    p, _ = joined(bar, [(0, -20), (0, -0.35)], [(2.5, -20), (2.5, 1.4)])
    assert bar.corner == "a" and p[-1][1] == pytest.approx(-0.25, abs=0.01)


def test_the_centre_line_makes_the_corner_and_not_the_line_between_two_lanes():
    bar = a_bar(0.6, 5.0)
    joined(bar, [(0, -20), (0, 1.0)], [(2.5, -20), (2.5, -1.0)])
    assert bar.a[0] == pytest.approx(-0.06, abs=0.01)


def test_a_line_near_the_right_end_of_the_stop_line_does_not_make_the_corner():
    bar = a_bar(-1.5, 5.0)
    photos = Painted((0, 9, -0.25, 0.25, 180), (-9, 0, -0.25, 0.25, 100))
    joined(bar, [(0, -20), (0, -0.35)], [(4.6, -20), (4.6, -2.5)], photos=photos)
    assert bar.a[0] == pytest.approx(-0.06, abs=0.01) and bar.b[0] == 5


def test_from_the_junctions_side_the_corner_is_at_the_centre_lines_end_too():
    bar = a_bar(0.0, 5.0)
    joined(bar, [(1.3, 20), (1.3, 0.4)], [(4.6, 20), (4.6, 1.2)])
    assert bar.b[0] == 5


def test_a_line_in_two_pieces_in_a_bend_makes_one_corner():
    t = np.arange(0.4, 20, 0.2)[::-1] / 25
    line = np.column_stack([1.04 + 25 * (1 - np.cos(t - t[-1])), -25 * np.sin(t)])
    bar = a_bar(0.0, 5.0)
    far, near = joined(bar, line[:-12], line[-13:])
    assert np.allclose(far, line[:-12]) and near[-1][1] == pytest.approx(-0.25, abs=0.02)


def test_a_dash_on_the_junctions_side_ends_at_the_far_face():
    (p,) = joined(a_bar(0.0, 5.0), [(0.3, 0.1), (0.3, 3.1)])
    assert np.allclose(p, [(0.3, 0.25), (0.3, 3.1)], atol=0.01)


def test_a_line_that_loops_back_to_the_stop_line_is_read():
    assert joined(a_bar(0.0, 5.0), [(0, 0.1), (0, -10), (3, -10), (1, 1.5)])
    bar = a_bar(0.0, 5.0)
    (line,) = joined(bar, [(0, -0.6), (0, -10), (3, -10), (3, -0.6)])
    assert line[0][1] == pytest.approx(-0.25, abs=0.02) and bar.a[0] == pytest.approx(-0.06, abs=0.01)


@pytest.mark.parametrize("end", [-0.5, -0.65])
def test_a_line_before_a_piece_that_hardly_starts_reaches_the_stop_line(end):
    *_, line = joined(
        a_bar(0.0, 5.0), [(0, -20), (0, end)], [(0, end), (0, 2.5)] if end > -0.6 else [(0, end), (0, -0.5)]
    )
    assert line[-1][1] == pytest.approx(-0.25, abs=0.02)


def test_from_the_junctions_side_the_line_at_the_bars_end_comes_first():
    bar = a_bar(0.0, 5.0)
    side = bar.out * bar.across[1]
    centre, lane = joined(bar, [(0, -side * -20), (0, side * -1.25)], [(2.5, side * -20), (2.5, side * -0.55)])
    assert abs(centre[-1][1]) == pytest.approx(0.25, abs=0.02) and bar.corner


@pytest.mark.parametrize("radius", [25.0, -25.0, 60.0, -60.0])
def test_both_strokes_of_a_mixed_line_end_at_the_stop_line_in_a_bend(radius):
    def stroke(off, end):
        t = np.arange(-end, 15, 0.2)[::-1] / abs(radius)
        r = abs(radius) + off * np.sign(radius)
        return np.column_stack([np.sign(radius) * (abs(radius) - r * np.cos(t)), -r * np.sin(t)])

    bar = a_bar(0.0, 5.0)
    paths = joined(bar, stroke(-0.12, -0.6), stroke(0.12, -2.1))
    assert all(p[-1][1] == pytest.approx(-0.25, abs=0.02) for p in paths)
    whole = stroke(0, -0.4)
    far, near = joined(a_bar(0.0, 5.0), whole[:-12], whole[-13:])
    assert np.allclose(far, whole[:-12]) and near[-1][1] == pytest.approx(-0.25, abs=0.02)


def test_only_the_nearest_piece_of_a_line_is_carried_on_to_the_stop_line():
    before, strokes = [(0, -20), (0, -2.5)], [[(x, -2.5), (x, -0.5)] for x in (-0.12, 0.12)]
    got = joined(a_bar(0.0, 5.0), before, *strokes)
    assert np.allclose(got[0], before) and all(p[-1][1] == pytest.approx(-0.25, abs=0.01) for p in got[1:])


def test_a_stop_line_is_fitted_to_the_centre_line_of_its_own_road():
    bar, path = a_bar(0.0, 5.0), [(0, -12), (0, -1)]
    assert np.allclose(joined(bar, path, kind="side centre")[0], path) and not bar.corner


def test_a_line_on_the_junctions_side_does_not_cut_the_stop_line():
    bar = a_bar(-5.0, 5.0)
    joined(bar, [(0, 12), (0, 1)], photos=Painted((-9, 0, -0.25, 0.25, 180), (0, 9, -0.25, 0.25, 110)))
    assert (bar.a[0], bar.b[0]) == (-5, 5)


def test_a_stop_line_is_for_the_nearest_junction(monkeypatch):
    def seen(found, *_):
        bar = Bar(np.array([24.0, -3.0]), np.array([24.0, 0.0]), 60, 60, 90, 0, 0, 0.0, 1.0, [])
        bar.arm = (0.0, 0)
        return [bar], []

    arm = lambda *x: SimpleNamespace(route=True, way={}, line=np.array([(u, 0.0) for u in x]))  # noqa: E731
    near = SimpleNamespace(at=np.array([30.0, 0.0]), arms=[arm(30.0, 0.0)])
    before = SimpleNamespace(at=np.array([0.0, 0.0]), arms=[arm(0.0, 45.0)])
    monkeypatch.setattr(road_paint.paint_junctions, "candidates", lambda *_: [])
    monkeypatch.setattr(road_paint.paint_junctions, "across_arms", seen)
    monkeypatch.setattr(road_paint.paint_junctions, "believed", lambda *_: True)
    picture = np.zeros((400, 400))
    grouped = SimpleNamespace(at=np.array([38.0, 0.0]), arms=near.arms)
    for order in ([before, near], [near, before], [before, grouped], [grouped, before]):
        nowhere = lambda p: np.zeros(len(p), bool)  # noqa: E731
        (bar,), _ = road_paint._bars(order, [(picture,) * 3] * 2, None, None, [], np.zeros((1, 2)), nowhere)
        assert (bar.out * bar.across)[0] == -1


def test_a_line_that_crosses_a_stop_line_does_not_take_its_place(monkeypatch):
    def seen(*_):
        first = Bar(np.array([8.0, -7.0]), np.array([8.0, 1.0]), 60, 60, 90, 0, 0, 0.0, 1.0, [], arm=(0.0, 0))
        other = Bar(np.array([6.2, -3.0]), np.array([9.2, -3.0]), 60, 60, 90, 0, 0, 0.0, 1.0, [], arm=(0.0, 1))
        return [first, other], []

    arm = lambda route, *p: SimpleNamespace(route=route, way={}, line=np.array(p, float))  # noqa: E731
    arms = [arm(True, (0, 0), (30, 0)), arm(False, (7.0, 0), (7.0, -30))]
    js = [SimpleNamespace(at=np.zeros(2), arms=arms), SimpleNamespace(at=np.zeros(2), arms=arms)]
    monkeypatch.setattr(road_paint.paint_junctions, "candidates", lambda *_: [])
    monkeypatch.setattr(road_paint.paint_junctions, "across_arms", seen)
    monkeypatch.setattr(road_paint.paint_junctions, "believed", lambda *_: True)
    nowhere = lambda p: np.zeros(len(p), bool)  # noqa: E731
    pictures = [(np.zeros((400, 400)),) * 3] * 2
    (bar,), _ = road_paint._bars(js, pictures, None, None, [], np.zeros((1, 2)), nowhere)
    assert bar.centre == "centre" and bar.out


def test_the_centre_line_at_a_stop_line_is_of_the_one_it_starts_from(monkeypatch):
    bar = lambda x, **k: Bar(np.array([x, 2.0]), np.array([x, 5.0]), 60, 60, 90, 0, 0, 0.0, 1.0, [], **k)  # noqa: E731
    stub = (np.array([90.0, 3.2]), np.array([97.1, 3.2]), 2)
    bars = [bar(98.0, centre="centre", starts=[np.array([93.55, 3.2])]), bar(89.7, centre="side centre")]
    monkeypatch.setattr(road_paint, "_bars", lambda *_: (bars, [stub]))
    lines, *_ = road_paint.read(the_road(), Drawn([]))
    assert [k for k, p, *_ in lines if "centre" in k and abs(p[0, 1] - 3.2) < 0.3] == ["centre"]


def ridge_of(dashes, solid=20.0, more=20.0):
    out = np.zeros(2000)
    out[200:1800] = solid
    for a, b in dashes:
        out[a:b] += more
    return out


@pytest.mark.parametrize("more", [0.0, 6.0, 20.0])
def test_a_solid_line_under_an_arrow_is_dashes_as_far_as_they_are_seen(more):
    dashes = [(round(u), round(u) + 15) for u in np.arange(700, 1200, 21.65)]
    arrows = np.zeros(2000, bool)
    arrows[935:965] = True
    runs = [(200, 950, "solid", 3), (950, 1050, "solid", 3), (1050, 1800, "solid", 3)]
    got = paint_lines._dashed_at(arrows, arrows, runs, ridge_of(dashes, more=more))
    solid, drawn = ([q for q in got if q[2] == k] for k in ("solid", "3/1.3"))
    assert solid[0][0] == 200 and solid[-1][1] == 1800 and all(q[1] < 965 or q[0] > 935 for q in solid)
    assert not any(q[0] < 965 and q[1] > 935 for q in got) and {q[3] for q in got} == {3}
    if more:
        assert abs(solid[0][1] - 700) < 70 and abs(solid[1][0] - 1200) < 70
        assert all(min(abs(q[0] - a) for a, _ in dashes) <= 3 for q in drawn if 700 < q[0] < 1180)
    else:
        assert 4 <= len(drawn) <= 6 and solid[0][1] > 840 and solid[1][0] < 1060


def test_a_solid_line_beside_the_dashes_of_an_arrow_stays_whole():
    arrows = np.zeros(2000, bool)
    arrows[935:965] = True
    dashes = [(round(u), round(u) + 15) for u in np.arange(700, 1200, 21.65)]
    runs = [(200, 690, "solid", 3), *((a, b, "3/1.3", 3) for a, b in dashes), (1210, 1800, "solid", 3)]
    ridge = ridge_of(dashes, solid=0.0)
    ridge[200:690] = ridge[1210:1800] = 20
    assert paint_lines._dashed_at(arrows, arrows, runs, ridge) == runs


def test_no_solid_line_is_left_under_an_arrow_near_its_end():
    dashes = [(round(u), round(u) + 15) for u in np.arange(700, 1000, 21.65)]
    arrows = np.zeros(2000, bool)
    arrows[935:965] = True
    got = paint_lines._dashed_at(
        arrows, arrows, [(200, 990, "solid", 3), (990, 1800, "mixed 3/10", 3)], ridge_of(dashes)
    )
    assert [q[:3] for q in got if q[1] > 940] == [(q[0], q[1], "3/1.3") for q in got if 964 < q[0] < 990] + [
        (990, 1800, "mixed 3/10")
    ]


def noisy(seed, sigma=3.0):
    noise = gaussian_filter1d(np.random.default_rng(seed).normal(size=2000), 2)
    return noise / noise.std() * sigma


@pytest.mark.parametrize("period", [4.25, 4.33, 4.42])
def test_the_dashes_of_an_arrow_never_touch(period):
    arrows = np.zeros(2000, bool)
    arrows[935:965] = True
    dashes = [(round(u), round(u) + 15) for u in np.arange(600, 1400, period / paint_lines.STEP)]
    for seed in range(20):
        ridge = ridge_of(dashes, more=10.0) + noisy(seed)
        got = [q for q in paint_lines._dashed_at(arrows, arrows, [(200, 1800, "solid", 3)], ridge) if q[2] == "3/1.3"]
        assert len(got) > 10 and min(b[0] - a[1] for a, b in zip(got, got[1:], strict=False)) >= 3


def test_a_noisy_solid_line_is_dashes_only_near_the_arrow():
    arrows = np.zeros(2000, bool)
    arrows[935:965] = True
    long = []
    for seed in range(40):
        got = paint_lines._dashed_at(arrows, arrows, [(200, 1800, "solid", 3)], ridge_of([]) + noisy(seed))
        dashes = [q for q in got if q[2] == "3/1.3"]
        long.append((dashes[-1][1] - dashes[0][0]) * paint_lines.STEP)
    assert np.median(long) < 35 and np.percentile(long, 90) < 60


def test_no_solid_line_is_left_under_an_arrow_whatever_is_seen():
    for seed in range(300):
        arrows = np.zeros(2000, bool)
        at = 205 + 5 * seed
        arrows[at : at + 30] = True
        got = paint_lines._dashed_at(arrows, arrows, [(200, 1800, "solid", 3)], ridge_of([]) + noisy(seed))
        assert not any(q[0] < min(at + 30, 1800) and q[1] > at for q in got)


@pytest.mark.parametrize("solid", [False, True])
def test_between_two_arrows_of_a_row_there_are_only_dashes(solid):
    def arrow(at, forward):
        parts = [(at, at + 4, -0.1, 0.1), (at + 4, at + 6, -0.45, 0.45)]
        return parts if forward else [(at + 2, at + 6, -0.1, 0.1), (at, at + 2, -0.45, 0.45)]

    road = the_road()
    drawn = Drawn([*arrow(200, True), *arrow(245, not solid)])
    strip = paint_lines.unroll(road.cl, drawn, *road_paint._main_road(road))
    line = paint_lines.Line(np.zeros(len(strip)), [(a, a + 200, "solid", 1) for a in range(700, 1900, 200)])
    shapes, line, _ = paint_lines.arrows(strip, line, np.zeros(len(strip), bool))
    assert len(shapes) == 2
    assert any(q[2] == "solid" and 1035 < q[0] and q[1] < 1225 for q in line.runs) == solid


def test_a_solid_piece_apart_between_two_arrows_of_a_row_is_dashes():
    arrows, between = np.zeros(2000, bool), np.zeros(2000, bool)
    arrows[1000:1030] = arrows[1225:1255] = True
    between[1030:1225] = True
    runs = [(700, 990, "solid", 3), (1050, 1200, "solid", 3), (1270, 1900, "solid", 3)]
    got = paint_lines._dashed_at(arrows, between, runs, ridge_of([]))
    assert len([q for q in got if 1050 <= q[0] and q[1] <= 1200 and q[2] == "3/1.3"]) >= 5
    assert not any(q[2] == "solid" and 990 < q[0] < 1225 for q in got)


def test_the_solid_line_after_an_arrow_keeps_its_wear():
    arrows = np.zeros(2000, bool)
    arrows[935:965] = True
    runs = [(200, 945, "solid", 1), (945, 1800, "solid", 5)]
    got = paint_lines._dashed_at(arrows, arrows, runs, ridge_of([]))
    assert [q[3] for q in got if q[2] == "solid"] == [1, 5]
    assert all(q[3] == (1 if q[0] < 945 else 5) for q in got)


def test_a_solid_line_without_an_arrow_and_a_mixed_one_stay():
    dashes = [(round(u), round(u) + 15) for u in np.arange(700, 1200, 21.65)]
    arrows, runs = np.zeros(2000, bool), [(200, 1800, "solid", 3)]
    assert paint_lines._dashed_at(arrows, arrows, runs, ridge_of(dashes)) == runs
    arrows[935:965], runs = True, [(200, 1800, "mixed 3/1.3", 3)]
    assert paint_lines._dashed_at(arrows, arrows, runs, ridge_of(dashes)) == runs


def test_the_centre_line_at_a_stop_line_is_its_roads_wherever_it_is(monkeypatch):
    bar = Bar(np.array([98.0, -3.0]), np.array([98.0, 3.2]), 60, 60, 90, 0, 0, 0.0, 1.0, [], centre="centre", out=0.0)
    stub = (np.array([90.0, 3.2]), np.array([97.5, 3.2]), 2)
    monkeypatch.setattr(road_paint, "_bars", lambda *_: ([bar], [stub]))
    lines, *_ = road_paint.read(the_road(), Drawn([]))
    assert "centre" in {k for k, p, *_ in lines if abs(p[0, 1] - 3.2) < 0.3 and 85 < p[0, 0] < 98}
