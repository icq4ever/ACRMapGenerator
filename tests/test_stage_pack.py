"""Export of a stage pack (export/stage_pack.py, export/pack_zip.py; the format: docs/acrmgpack.md)."""

import base64
import hashlib
import io
import json
import lzma
import re
import shutil
import struct
import zipfile

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from acr_map_generator import logo_style, menu_pictures
from acr_map_generator.core import ir_level, sealing, share, signing
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.stage import PERSONAL
from acr_map_generator.export import menu_images, pack_zip, stage_pack

AUTHOR = {"name": "Someone", "email": "someone@example.org", "url": "https://example.org"}


def _ir(ir_id, name, tokens=("corner",), variants=()):
    n = 5
    timing = [
        {"type": t, "gate": g, "distance": 10.0 * g} for t, g in (("start", 1), ("time", 2), ("time", 3), ("finish", 4))
    ]
    return {
        "schema": "acrxs/stage-ir",
        "version": 2,
        "builder": ir_level.written(),
        "id": ir_id,
        "name": name,
        "location": {"id": "x", "name": "La Fauge", "country": "FR"},
        "length_m": 30.0,
        "coordinates": {"origin": {"crs": "EPSG:2154", "easting": 900000.0, "northing": 6400000.0}},
        "centreline": [[10.0 * i, 500.0 + i, 0.0] for i in range(n)],
        "gates": [{"distance": 10.0 * i} for i in range(n)],
        "timing": timing,
        "pacenotes": {"tokens": [{"kind": t} for t in tokens]},
        "surface_mix": {"Tarmac": 100},
        "difficulty": {"level": 7, "band": "Medium", "width_m": None, "corners_per_km": 9.1, "changes": 0},
        "variants": list(variants),
    }


@pytest.fixture
def project(example_location, tmp_path, monkeypatch):
    """The project x with its stages t and t2 built (a small Stage IR each)."""
    monkeypatch.setattr(menu_images, "LOCAL", tmp_path / "local")
    url = "data:image/png;base64," + base64.b64encode(b"drawn").decode()
    monkeypatch.setattr(logo_style, "previews", lambda builder, name, styles: dict.fromkeys(styles, url))
    monkeypatch.setattr(logo_style, "own_preview", lambda builder, own, style, **kw: url)
    folder = example_location()
    p = folder.parent
    other = p / "t2"
    shutil.copytree(folder, other)
    for f in list(other.iterdir()):
        f.rename(f.with_name("t2" + f.name[1:]))
    stage_mod.set_location_author(p, AUTHOR)
    stage_mod.set_project_licence(p, "CC BY-SA 4.0")
    for s in ("t", "t2"):
        build(p, s)
    return p


def build(p, s, **changes):
    from acr_map_generator.builds.view_cache import ir_paths

    st = stage_mod.load_stage(f"x_{s}")
    path = ir_paths(st)[0]
    path.parent.mkdir(parents=True, exist_ok=True)
    ir = {**_ir(path.parent.name, st.config.stage.name), **changes}
    ir["location"]["country"] = st.config.location.country
    path.write_text(json.dumps(ir), encoding="utf-8")
    (path.parent / "collision.glb").write_bytes(b"glTF" + bytes(1000))
    (path.parent / "roadside.geojson").write_text("{}", encoding="utf-8")
    (path.parent / "CREDITS.md").write_text("old", encoding="utf-8")
    (path.parent / "menu").mkdir(exist_ok=True)
    (path.parent / "menu" / "logo.png").write_bytes(b"old")
    return path


def _open(r):
    with zipfile.ZipFile(r["path"]) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_the_pack_is_as_the_format_has_it(project, tmp_path):
    (project / "logo.png").write_bytes(b"logo")
    (project / "t" / "t.art.png").write_bytes(b"art")
    r = stage_pack.export(project, ["x_t", "x_t2"], tmp_path / "out")
    assert r["path"].endswith("x-v1.acrmgpack") and r["new_key"] and not r["same"] and not r["private"]
    files = _open(r)
    names = list(files)
    assert names[:2] == ["pack.json", "pack.sig"] and names[2] == "preview/logo.png" and names[3:] == sorted(names[3:])
    assert set(names[2:]) == {
        "preview/logo.png",
        "location/logo.png",
        "stages/t/CREDITS.md",
        "stages/t/collision.glb",
        "stages/t/menu/art.png",
        "stages/t/stage.json",
        "stages/t2/CREDITS.md",
        "stages/t2/collision.glb",
        "stages/t2/stage.json",
    }
    d = json.loads(files["pack.json"])
    assert signing.check_pack(files["pack.sig"], files["pack.json"]) == signing.public_key()
    assert {f["path"]: (f["size"], f["sha256"]) for f in d["files"]} == {
        n: (len(b), hashlib.sha256(b).hexdigest()) for n, b in files.items() if n not in ("pack.json", "pack.sig")
    }
    assert (d["schema"], d["version"], d["revision"]) == ("acrmg/pack", 1, 1)
    assert share.UID.fullmatch(d["location"]["uid"]) and d["location"]["settings"]["weather"] != "auto"
    s = d["stages"][0]
    assert (s["folder"], s["revision"], s["splits"], s["variants"]) == ("t", 1, 2, [])
    assert s["builder"] == ir_level.written() and "width_m" not in s["difficulty"]
    assert s["start"] == s["line"][0] and s["elevation"]["profile"] == [[0, 501], [10, 502], [20, 503], [30, 504]]
    assert hashlib.sha256(open(r["path"], "rb").read()).hexdigest() == r["sha256"]


def test_the_road_from_the_finish_to_the_stop(project, tmp_path):
    ir = _ir("i", "n")
    ir["centreline"] += [[50.0, 505.0, 0.0], [60.0, 506.0, 9.0], [70.0, 507.0, 0.0]]
    ir["gates"] += [{"distance": d} for d in (50.0, 60.0, 70.0)]
    ir["triggers"] = [{"name": "EndSequenceTriggerBox", "distance": 65.0, "position": [65.0, 506.5, 4.0]}]
    build(project, "t", **{k: ir[k] for k in ("centreline", "gates", "triggers")})
    with_stop, without = json.loads(_open(stage_pack.export(project, ["x_t", "x_t2"], tmp_path / "out"))["pack.json"])[
        "stages"
    ]
    assert with_stop["to_stop"][0] == with_stop["finish"] and len(with_stop["to_stop"]) == 4
    assert with_stop["to_stop"][-1][0] > with_stop["finish"][0] and "to_stop" not in without


def test_the_authors_email_only_when_asked(project, tmp_path):
    for ask in (False, True):
        r = stage_pack.export(project, ["x_t"], tmp_path / str(ask), email=ask)
        files = _open(r)
        for n in ("pack.json", "stages/t/CREDITS.md"):
            assert (b"someone@example.org" in files[n]) is ask
            assert b"Someone" in files[n]


@pytest.fixture
def site(monkeypatch):
    """The hub's site: its private key, with the public one known to the app."""
    private = X25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()
    monkeypatch.setenv(sealing.VARIABLE, base64.b64encode(public).decode())
    return private


def test_whom_it_is_for_is_kept_for_the_next_export(project, tmp_path, site):
    def place(**kw):
        r = stage_pack.export(project, ["x_t"], tmp_path / "out", **kw)
        return r["revision"], json.loads(_open(r)["pack.json"])["location"].get("access")

    assert stage_pack.plan(project)["access"] == "free"
    assert place() == (1, None)
    assert place(access="supporter") == (2, "supporter") == place(access="supporter")
    assert stage_pack.plan(project)["access"] == "supporter"
    assert place() == (3, None) and stage_pack.plan(project)["access"] == "free"
    with pytest.raises(ValueError, match="one of free, supporter"):
        place(access="other")


def test_a_pack_for_everyone_has_the_projects_licence(project, tmp_path):
    for name in stage_mod.LICENCES:
        stage_mod.set_project_licence(project, name)
        files = _open(stage_pack.export(project, ["x_t"], tmp_path))
        head, text = json.loads(files["pack.json"]), files["stages/t/CREDITS.md"].decode()
        assert head["licence"] == {"name": name, "url": stage_mod.LICENCES[name]} and "licence_open" not in head
        assert f"Licence: {name}" in text and "open to everyone" not in text
        assert ("Do not share the game files" in text) or name == PERSONAL  # that one says it in its own words


def test_the_record_of_an_export_that_could_be_passed_on_is_still_read(project, tmp_path):
    stage_pack.export(project, ["x_t"], tmp_path)
    f = share.location_share(project)
    f.write_text(json.dumps({**json.loads(f.read_text("utf-8")), "pass_on": True}), "utf-8")
    assert stage_pack.plan(project)["revision"] == 1 == stage_pack.export(project, ["x_t"], tmp_path)["revision"]
    assert "pass_on" not in f.read_text("utf-8")


def test_a_pack_for_supporters_names_the_licence_it_has_once_it_is_for_everyone(project, tmp_path, site):
    def export():
        r = stage_pack.export(project, ["x_t"], tmp_path, access="supporter")
        files = _open(r)
        d = json.loads(files["pack.json"])
        return r["revision"], d["licence"]["name"], d.get("licence_open"), files["stages/t/CREDITS.md"].decode()

    n, now, later, text = export()
    assert (n, now) == (1, PERSONAL)
    assert later == {"name": "CC BY-SA 4.0", "url": stage_mod.LICENCES["CC BY-SA 4.0"]}
    assert f"Licence: {PERSONAL}" in text and "its licence is CC BY-SA 4.0" in text and "(.pak, .ucas, .utoc)" in text
    assert export()[0] == 1
    stage_mod.set_project_licence(project, "CC BY 4.0")  # a change of that licence alone is a new revision
    n, now, later, _ = export()
    assert (n, now, later["name"]) == (2, PERSONAL, "CC BY 4.0")
    stage_mod.set_project_licence(project, PERSONAL)
    _, now, later, text = export()
    assert (now, later) == (PERSONAL, None) and "open to everyone" not in text


def test_the_sites_key_is_the_one_the_server_has():
    assert sealing.key_id(sealing.SITE_KEY) == "ea19ce8db40a5566"  # another one: no pack sealed for it would open


def test_no_pack_for_supporters_before_the_site_has_a_key(project, tmp_path, monkeypatch):
    monkeypatch.delenv(sealing.VARIABLE, raising=False)
    monkeypatch.setattr(sealing, "SITE_KEY", "")
    assert stage_pack.plan(project)["supporter"] is False
    with pytest.raises(stage_pack.PackError, match="cannot be made yet"):
        stage_pack.export(project, ["x_t"], tmp_path, access="supporter")
    assert not list(tmp_path.glob("*.acrmgpack*"))


def test_a_pack_for_supporters_is_opened_by_the_site_alone(project, tmp_path, site):
    plain = _open(stage_pack.export(project, ["x_t"], tmp_path / "free"))
    r = stage_pack.export(project, ["x_t"], tmp_path / "out", access="supporter")
    files = _open(r)
    d = json.loads(files["pack.json"])
    assert d["licence"]["name"] == PERSONAL
    assert PERSONAL.encode() in files["stages/t/CREDITS.md"] and b"Free to share" not in files["stages/t/CREDITS.md"]
    uid, public = d["location"]["uid"], signing.public_key()
    key = sealing.unwrap(d["sealed"], site, public, uid)
    opened = 0
    for f in d["files"]:
        raw = files[f["path"]]
        if stage_pack.is_sealed(f["path"]):
            assert hashlib.sha256(raw).hexdigest() != f["sha256"] and plain[f["path"]] not in raw
            packed = sealing.unseal(key, f["path"], raw)
            data = lzma.decompress(
                packed[9:], lzma.FORMAT_RAW, filters=[{"id": lzma.FILTER_LZMA1, "dict_size": 8 << 20}]
            )
            assert data == plain[f["path"]]
            raw, opened = data, opened + 1
            with pytest.raises(sealing.SealError):  # bound to its path
                sealing.unseal(key, "stages/t/other.json", files[f["path"]])
        assert (len(raw), hashlib.sha256(raw).hexdigest()) == (f["size"], f["sha256"])
    assert opened
    other = base64.b64encode(b"\1" * 32).decode()
    for wrong in ((X25519PrivateKey.generate(), public, uid), (site, other, uid), (site, public, uid[:-1] + "x")):
        with pytest.raises(sealing.SealError):
            sealing.unwrap(d["sealed"], *wrong)
    again = stage_pack.export(project, ["x_t"], tmp_path / "out", access="supporter")
    assert again["same"] and again["sha256"] == r["sha256"]


def test_private_pictures_stay_out_and_are_named(project, tmp_path):
    local = tmp_path / "local" / "locations" / "x"
    local.mkdir(parents=True)
    for n in ("logo.png", "t.art.png"):
        (local / n).write_bytes(b"private")
    (project / "logo.png").write_bytes(b"own")
    r = stage_pack.export(project, ["x_t"], tmp_path / "out")
    assert sorted(r["private"]) == sorted(str(local / n) for n in ("logo.png", "t.art.png"))
    files = _open(r)
    assert files["location/logo.png"] == b"own" and "stages/t/menu/art.png" not in files


def test_the_living_crowd_goes_in_with_its_season(project, tmp_path):
    def add(s, more):
        f = project / s / f"{s}.toml"
        f.write_text(f.read_text(encoding="utf-8") + more, encoding="utf-8")

    one = '\n[[rally.objects]]\nkind = "spectator"\nat = [1.2, 41.2]\n'
    add("t", one)
    add("t2", "\n[rally]\nliving_crowd = false\n" + one)
    d = json.loads(_open(stage_pack.export(project, ["x_t", "x_t2"], tmp_path / "out"))["pack.json"])
    assert d["stages"][0]["settings"]["crowd"] in ("autumn", "summer") and "crowd" not in d["stages"][1]["settings"]


def test_auto_weather_goes_by_the_latitude_in_a_country_not_listed(project, tmp_path):
    from acr_map_generator import weather
    from acr_map_generator.install import stage_spec
    from acr_map_generator.session import Session

    text = '\n[[rally.objects]]\nkind = "spectator"\nat = [1.2, 41.2]\n'
    for f in (stage_mod.location_file(project), project / "t" / "t.toml"):
        s = re.sub(r"(?m)^country = .*$", 'country = "PL"', f.read_text(encoding="utf-8"))
        f.write_text(s + (text if f.suffix == ".toml" else ""), encoding="utf-8")
    for s in ("t", "t2"):
        r = project / s / f"{s}.route.geojson"
        d = json.loads(r.read_text(encoding="utf-8"))
        d.setdefault("properties", {})["code"] = s.upper()

        def north(c):
            return [c[0], c[1] + 9.0, *c[2:]] if isinstance(c[0], (int, float)) else [north(x) for x in c]

        for x in d["features"]:
            x["geometry"]["coordinates"] = north(x["geometry"]["coordinates"])
        r.write_text(json.dumps(d), encoding="utf-8")
        build(project, s)
    location = stage_mod.read_location(project)
    lat = Session(stage_mod.location_file(project)).latitude()
    assert weather.of_project(project, location)["lat"] == lat and 45 < lat < 57
    settings = json.loads(_open(stage_pack.export(project, ["x_t"], tmp_path / "out"))["pack.json"])
    assert settings["location"]["settings"]["weather"] == "Alsace" == weather.region(location | {"lat": lat})
    assert settings["stages"][0]["settings"]["crowd"] == "autumn" == stage_spec.crowd(stage_mod.load_stage("x_t"))


def test_a_stage_renumbered_since_its_build_is_built_again(project, tmp_path):
    build(project, "t2", id="x_t")  # built as t, which another stage is now
    rows = {s["id"]: s["problem"] for s in stage_pack.plan(project)["stages"]}
    assert "x_t" in rows["x_t2"]["text"] and rows["x_t"] is None
    with pytest.raises(stage_pack.PackError, match="build it again"):
        stage_pack.export(project, ["x_t", "x_t2"], tmp_path / "out")


def test_only_the_stage_changed_gets_a_new_revision(project, tmp_path):
    ids, out = ["x_t", "x_t2"], tmp_path / "out"
    first = stage_pack.export(project, ids, out)
    again = stage_pack.export(project, ids, out)
    assert again["same"] and again["sha256"] == first["sha256"] and not again["new_key"]
    build(project, "t2", length_m=31.0)
    r = stage_pack.export(project, ids, out)
    assert r["path"].endswith("x-v2.acrmgpack") and [s["revision"] for s in r["stages"]] == [1, 2]
    one, two = (json.loads(_open(x)["pack.json"]) for x in (first, r))
    assert one["location"]["uid"] == two["location"]["uid"]
    assert [s["uid"] for s in one["stages"]] == [s["uid"] for s in two["stages"]]


def test_a_damaged_pack_there_is_written_again(project, tmp_path):
    r = stage_pack.export(project, ["x_t"], tmp_path)
    with open(r["path"], "r+b") as f:
        f.seek(-400, io.SEEK_END)
        f.write(b"\0" * 8)
    again = stage_pack.export(project, ["x_t"], tmp_path)
    assert not again["same"] and again["revision"] == 1 and len(_open(again)) == 6


@pytest.mark.parametrize(
    "changes, says",
    [
        ({"builder": None}, "once more"),
        ({"pacenotes": {"tokens": []}}, "no pacenotes"),
        ({"pacenotes": None}, "no pacenotes"),
        ({"name": "Another"}, "another name"),
        ({"variants": [{"name": "gone", "label": "Gone", "file": "variants/gone/stage.json"}]}, "variants changed"),
        ({"gates": []}, "build the stage again"),
    ],
)
def test_a_stage_that_cannot_go_in_says_why(project, tmp_path, changes, says):
    build(project, "t", **changes)
    rows = {s["id"]: s["problem"] for s in stage_pack.plan(project)["stages"]}
    assert says in rows["x_t"]["text"] and rows["x_t2"] is None
    with pytest.raises(stage_pack.PackError, match=says):
        stage_pack.export(project, ["x_t"], tmp_path / "out")
    assert not (tmp_path / "out").exists() and not signing.has_key()
    stage_pack.export(project, ["x_t2"], tmp_path / "out")  # the other one can be shared meanwhile


def test_a_stage_not_built_and_a_project_without_a_licence(project):
    shutil.rmtree(project / "t" / "stage_ir")
    assert "not built" in stage_pack.plan(project)["stages"][0]["problem"]["text"]
    assert stage_pack.plan(project)["problem"] is None
    stage_mod.set_project_licence(project, "")
    assert "licence" in stage_pack.plan(project)["problem"]["text"]


def test_a_strange_file_in_a_stage_ir_is_not_shared(project, tmp_path):
    f = build(project, "t").with_name("notes.txt")
    f.write_text("mine", encoding="utf-8")
    assert "notes.txt" in stage_pack.plan(project)["stages"][0]["problem"]["text"]
    with pytest.raises(stage_pack.PackError, match="notes.txt"):
        stage_pack.export(project, ["x_t"], tmp_path / "out")


def test_a_stop_leaves_no_pack_and_takes_no_revision(project, tmp_path):
    def stop(done, total):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        stage_pack.export(project, ["x_t"], tmp_path / "out", progress=stop)
    assert list((tmp_path / "out").iterdir()) == []
    assert share.read(share.location_share(project))["revision"] == 0


# --- the ZIP ---

FILES = [("a.json", pack_zip.DEFLATE, b"{}" * 50), ("b/c.bin", pack_zip.LZMA, bytes(range(256)) * 90), ("d", 14, b"")]


def _zip(entries, big=pack_zip._MAX32) -> bytes:
    f = io.BytesIO()
    pack_zip.write(f, entries, big=big)
    return f.getvalue()


@pytest.mark.parametrize("big", [pack_zip._MAX32, 60])  # 60: ZIP64, as past 4 GB
def test_python_reads_the_zip(big):
    b = _zip(FILES, big)
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        assert [(i.filename, i.compress_type, z.read(i)) for i in z.infolist()] == FILES
    assert (b"PK\x06\x06" in b) is (big == 60)


def test_the_local_headers_have_what_the_directory_has():
    b = _zip(FILES)
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        for i in z.infolist():
            sig, _, flags, method, _, _, crc, packed, size, n, extra = struct.unpack_from(
                "<4s5H3L2H", b, i.header_offset
            )
            assert (sig, flags & 8, extra) == (b"PK\x03\x04", 0, 0)
            assert (method, crc, packed, size) == (i.compress_type, i.CRC, i.compress_size, i.file_size)
            if method == pack_zip.LZMA:
                assert struct.unpack_from("<BBHBI", b, i.header_offset + 30 + n) == (9, 4, 5, 0x5D, 8 << 20)
        assert z.infolist()[0].header_offset == 0
    assert b == _zip(FILES)  # the same files, the same bytes


def test_many_files_keep_their_order():
    many = [(f"f{i:03}", pack_zip.LZMA, bytes([i % 256]) * (i * 7 % 5000)) for i in range(200)]
    with zipfile.ZipFile(io.BytesIO(_zip(many))) as z:
        assert [(n, z.read(n)) for n in z.namelist()] == [(n, b) for n, _, b in many]


def test_the_pack_command(project, tmp_path, monkeypatch, capsys):
    from acr_map_generator import cli

    def run(*args):
        monkeypatch.setattr("sys.argv", ["acr-map-generator", "pack", "x", *args])
        cli.main()
        return capsys.readouterr().out

    build(project, "t2", builder=None)
    out = run("--out", str(tmp_path / "out"))
    assert "left out" in out and "once more" in out and "no backup" in out
    assert (tmp_path / "out" / "x-v1.acrmgpack").is_file()
    out = run("t", "--out", str(tmp_path / "out"), "--key-backup", str(tmp_path / "key.pem"))
    assert "there already" in out and "no backup" not in out and signing.backed_up()
    for bad, says in (("t9", "no stage t9"), ("t2", "once more")):
        with pytest.raises(SystemExit, match=says):
            run(bad)


def test_the_aerial_photo_goes_in_only_where_the_ground_is_drawn_with_it(project, tmp_path):
    for s, native in (("t", True), ("t2", False)):
        f = project / s / f"{s}.toml"
        text = f.read_text(encoding="utf-8")
        assert "[native_ground]" not in text
        if native:
            f.write_text(text + "\n[native_ground]\nenabled = true\n", encoding="utf-8")
        bake = build(project, s).parent / "render" / "ground_bake"
        bake.mkdir(parents=True)
        (bake / "manifest.json").write_text("{}", encoding="utf-8")
    r = stage_pack.export(project, ["x_t", "x_t2"], tmp_path / "out")
    names = [n for n in _open(r) if "ground_bake" in n]
    assert names == ["stages/t2/render/ground_bake/manifest.json"]
    d = json.loads(_open(r)["pack.json"])
    assert ["native_ground" in s["settings"] for s in d["stages"]] == [True, False]


def test_every_problem_has_its_words():
    for code, text in stage_pack.PROBLEMS.items():
        values = {k: "1" for k in re.findall(r"{(\w+)}", text)}
        p = stage_pack.problem_of(stage_pack.PackError(code, **values))
        assert p["code"] == code and "{" not in p["text"]


def test_the_previews_are_the_logo_and_the_cropped_tile(project, tmp_path, monkeypatch):
    from PIL import Image

    im = Image.new("RGB", (2000, 1474), "red")
    im.paste("blue", (1000, 0, 2000, 1474))
    im.save(project / "tile.png")
    menu_pictures.write_tile(project, 1.0, 0.9, 0.5)  # the right side: all blue
    files = _open(stage_pack.export(project, ["x_t"], tmp_path / "out"))
    assert list(files)[2:4] == ["preview/logo.png", "preview/tile.jpg"] and files["preview/logo.png"] == b"drawn"
    tile = Image.open(io.BytesIO(files["preview/tile.jpg"]))
    assert tile.format == "JPEG" and tile.size == (812, 1474)
    assert all(tile.getpixel((x, 700))[2] > 240 for x in (5, 400, 806))

    def fails(*a, **kw):
        raise FileNotFoundError("pwsh")

    monkeypatch.setattr(logo_style, "previews", fails)
    r = stage_pack.export(project, ["x_t"], tmp_path / "out2")
    assert not r["logo"] and "preview/logo.png" not in _open(r)


@pytest.fixture
def written(tmp_path, monkeypatch):
    """The app with a pack just written, and what it opened."""
    from types import SimpleNamespace

    from acr_map_generator.gui import api as gui_api

    app = gui_api.Api()
    file = tmp_path / "a pack.acrmgpack"
    file.write_bytes(b"PK")
    app._pack = SimpleNamespace(result={"path": str(file)})
    opened = []
    monkeypatch.setattr(gui_api, "_open_path", lambda path, folder=False: opened.append((path, folder)) or {})
    return app, file, opened


def test_the_pack_written_is_opened_in_the_hub_app(written):
    app, file, opened = written
    app.pack_share()
    assert opened == [(file, False)]
    file.unlink()
    assert "not there any more" in app.pack_share()["error"] and len(opened) == 1
    app._pack = None
    assert "no file written" in app.pack_share()["error"]


@pytest.mark.parametrize(
    ("platform", "opener", "opens"),
    [("win32", r"C:\Hub\ACRMGHub.exe", True), ("win32", None, False), ("linux", None, None)],
)
def test_the_hub_app_is_offered_where_it_opens_packs(written, monkeypatch, platform, opener, opens):
    from acr_map_generator.gui import api as gui_api

    monkeypatch.setattr("sys.platform", platform)
    monkeypatch.setattr(gui_api, "_opener", lambda ending: opener if ending == ".acrmgpack" else None)
    hub = written[0].pack_hub()
    assert hub["opens"] is opens and hub["url"].startswith("https://github.com/icq4ever/")


@pytest.mark.skipif("sys.platform != 'win32'")
def test_windows_tells_a_file_type_nothing_opens():
    from acr_map_generator.gui.api import _opener

    assert _opener(".acrmg_no_such_type") is None


def test_a_stage_with_painted_lines_goes_in_without_the_3d_views_picture(project):
    from acr_map_generator.builds.view_cache import ir_paths

    ir = ir_paths(stage_mod.load_stage("x_t"))[0].parent
    (ir / "render").mkdir(exist_ok=True)
    for name in ("road_marks.glb", "road_marks.dds", "road_marks.png"):
        (ir / "render" / name).write_bytes(b"x")
    files = [n for n, _ in stage_pack._ir_files(stage_mod.load_stage("x_t"), ir)]
    assert {"render/road_marks.glb", "render/road_marks.dds"} <= set(files) and "render/road_marks.png" not in files
