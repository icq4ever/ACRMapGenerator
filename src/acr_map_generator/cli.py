"""Command line.

acr-map-generator new <project> --name NAME --country CC   an empty project: a location in the game's menu
acr-map-generator new <id>                   create <project>/<stage>/<stage>.toml from the template
acr-map-generator import-route <id> <file> [--pick CODE | --points] [--reverse] [--surface S] [--gravel G] [--dry-run]
acr-map-generator import-route --all <file> [--location NAME] [--prefix ID]   every stage (folder) of a file
                                             route, timing and surfaces from a GPX / KML / KMZ / GeoJSON file
acr-map-generator validate <id>              check a stage file
acr-map-generator build <id> [--to STEP] [--only STEP] [--force]
acr-map-generator status <id> [--json]       per-step state
acr-map-generator list [--json]              all stages
acr-map-generator install <id> ... [--json]  put built stages in the game
acr-map-generator install --all <project> [--json]     all the stages the project has built
acr-map-generator uninstall <id> ... [--json]          take stages out of the game
acr-map-generator uninstall --all <project> [--json]   all the project's
acr-map-generator pack <project> [stage ...] [--out DIR]   a stage pack to share (docs/acrmgpack.md)
acr-map-generator stage-ir <id> [--fit-host | --from-m A --to-m B] [--id ID]   one-off IR export
acr-map-generator preview <id>               hillshade PNG with roads, route and centreline
acr-map-generator sources [kind]             data providers
acr-map-generator game-files find WORD ... | extract PATH ... [--out DIR]   files of the installed game, here or on the other PC
acr-map-generator --remote [--port N] [--regenerate-pairing-key] [--refresh-game-data] [--game DIR] [--work DIR]
                                             remote mode: installs the stages of an app on another PC (remote/)
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from contextlib import redirect_stdout
from pathlib import Path

from . import pipeline
from .core import registry
from .core.stage import StageError, list_stages, load_stage, new_project, new_stage, stage_path
from .core.surfaces import SURFACE_NAMES


def _print_event(e: dict) -> None:
    ev = e["event"]
    if ev == "skip":
        print(f"[{e['step']}] up to date")
    elif ev == "start":
        print(f"[{e['step']}] building ({e.get('reason') or 'requested'})")
    elif ev == "done":
        print(f"[{e['step']}] done in {e['seconds']} s")
    elif ev == "error":
        print(f"[{e['step']}] FAILED: {e['error']}")


def cmd_new(args: argparse.Namespace) -> None:
    try:
        if args.name or args.country:  # a project, without a stage yet
            if not (args.name and args.country):
                raise StageError("a new project takes both --name and --country, e.g. --country FR")
            if args.location:
                raise StageError("--location is for a new stage, --name and --country for a new project")
            print(f"created {new_project(args.name, args.country, pid=args.id)}")
            print(f"next: import-route {args.id}_ss1 <file> (its first stage, from a GPX, KML, KMZ or GeoJSON file)")
            return
        p = new_stage(args.id, args.location)
    except (StageError, FileExistsError) as e:
        print(e if isinstance(e, StageError) else f"{e} exists")
        raise SystemExit(1) from None
    print(f"created {p}")
    print(f"next: import-route {args.id} <file> (or fill in the TODOs), then build {args.id}")


def cmd_import_route(args: argparse.Namespace) -> None:
    from .core.trace import TraceError
    from .process.route_import import RouteImportError, import_all, import_route

    kw = dict(
        use_points=args.points,
        reverse=args.reverse,
        surface=args.surface,
        gravel=args.gravel,
        crs=args.crs,
        roads_file=args.roads,
        dry_run=args.dry_run,
    )
    try:
        if args.all:
            if len(args.args) != 1:
                raise StageError("with --all give only the file: import-route --all <file>")
            results = import_all(args.args[0], location=args.location, prefix=args.prefix, country=args.country, **kw)
        else:
            if len(args.args) != 2:
                raise StageError("give the stage id and the file: import-route <id> <file> (or --all <file>)")
            stage, file = args.args
            loc = {k: v for k, v in (("name", args.location), ("country", args.country)) if v}
            results = [import_route(stage, file, pick=args.pick, location=loc or None, **kw)]
    except (TraceError, RouteImportError, StageError) as e:
        print(f"import-route: {e}")
        raise SystemExit(1) from None
    if args.dry_run:
        for res in results:
            print(f"--- {res.stage_path.name} (not written) ---")
            print(res.text)


def cmd_validate(args: argparse.Namespace) -> None:
    try:
        st = load_stage(args.stage)
    except StageError as e:
        print(e)
        raise SystemExit(1) from None
    c, a = st.config, st.area
    print(
        f"{st.name}: OK - {c.stage.name} ({c.location.name}, {c.location.country}), {len(st.line)} line points, roads {c.route.roads or '-'}"
    )
    folder = st.path.parent.parent.name  # the project's
    if c.location.id != folder:
        print(f"  note: the location id {c.location.id!r} is not its project folder's name {folder!r}")
    print(f"  area {a.west:.4f},{a.south:.4f} .. {a.east:.4f},{a.north:.4f} ({a.crs}, {a.resolution} m)")
    for kind in registry.KINDS:
        try:
            print(f"  {kind}: {registry.select(kind, a).info.id}")
        except LookupError as e:
            print(f"  {kind}: NO PROVIDER ({e})")


def cmd_build(args: argparse.Namespace) -> None:
    res = pipeline.build(args.stage, targets=args.to, only=args.only, force=args.force, on_event=_print_event)
    if any(r["status"] == "failed" for r in res):
        raise SystemExit(1)


def cmd_status(args: argparse.Namespace) -> None:
    rows = pipeline.status(args.stage)
    if args.json:
        print(json.dumps(rows, indent=1))
        return
    for r in rows:
        when = f" (built {r['built_at']}, {r['seconds']} s)" if r.get("built_at") else ""
        why = f": {r['reason']}" if r.get("reason") else ""
        print(f"{r['step']:11} {r['state']:8}{why}{when}")


def cmd_list(args: argparse.Namespace) -> None:
    out = []
    for sid in list_stages():
        try:
            st = load_stage(sid)
        except (StageError, FileNotFoundError) as e:
            error = str(e).splitlines()[0]
            out.append({"id": sid, "error": error})
            if not args.json:
                print(f"{sid:40} INVALID ({error})")
            continue
        rows = pipeline.status(st)
        ok = sum(r["state"] == "ok" for r in rows)
        total = sum(r["state"] != "n/a" for r in rows)
        c = st.config
        project = st.path.parent.parent.name
        out.append(
            {
                "id": sid,
                "project": project,
                "name": c.stage.name,
                "location": c.location.name,
                "country": c.location.country,
                "steps_ok": ok,
                "steps": total,
            }
        )
        if not args.json:
            print(f"{sid:40} {ok}/{total} steps ok  {c.stage.name} ({c.location.name}, {c.location.country})")
    if args.json:
        print(json.dumps(out, indent=1, ensure_ascii=False))


def _chosen(args: argparse.Namespace) -> tuple[str, list[str], list[str]]:
    """What install and uninstall are given: stage ids of one project, or --all and a project for all its stages. The
    project, the stages chosen, and all the project has. Raises for a name that is not there."""
    from .core.stage import stage_files

    stages: dict[str, list[str]] = {}
    for sid, f in stage_files().items():
        stages.setdefault(f.parent.parent.name, []).append(sid)
    if args.all:
        if len(args.names) != 1:
            raise RuntimeError("--all takes one project: --all <project>")
        pid = args.names[0]
        if pid not in stages:
            raise RuntimeError(f"no project {pid!r} with a stage (see: acr-map-generator list)")
        return pid, stages[pid], stages[pid]
    project_of = {sid: pid for pid, ids in stages.items() for sid in ids}
    for name in args.names:
        if name not in project_of:
            if name in stages:
                raise RuntimeError(f"{name} is a project: --all {name} is for all its stages")
            raise RuntimeError(f"no stage {name!r} (see: acr-map-generator list)")
    ids = list(dict.fromkeys(args.names))
    pids = sorted({project_of[sid] for sid in ids})
    if len(pids) > 1:
        raise RuntimeError(f"stages of one project at a time, these are of {', '.join(pids)}")
    return pids[0], ids, stages[pids[0]]


NO_ANSWER_S = 300.0  # the PC with the game silent for so long: a script does not wait for ever


def _run_job(make, as_json: bool) -> None:
    """Run an install's job to its end, its log shown as it goes (with --json on stderr, the result on stdout). make(log)
    gives the job, or raises with what is missing. Ends with exit code 1 when it failed, 130 when stopped by Ctrl+C."""

    def log(line: str) -> None:
        print(line, file=sys.stderr if as_json else sys.stdout, flush=True)

    try:
        job = make(log)
        job.patience = NO_ANSWER_S
        job.start()
    except (RuntimeError, ValueError, OSError) as e:
        if as_json:
            print(json.dumps({"state": "failed", "error": str(e)}, indent=1, ensure_ascii=False))
        else:
            print(e)
        raise SystemExit(1) from None
    while job.running:
        try:
            job.wait(0.5)  # not for ever: Ctrl+C is seen between two waits
        except KeyboardInterrupt:
            log("stopping (the install step itself, once started, is let finish) ...")
            job.cancel()
    if as_json:
        print(json.dumps(job.snapshot(), indent=1, ensure_ascii=False))
    if job.state != "done":
        raise SystemExit(130 if job.state == "cancelled" else 1)


def _other_pc(log, answers: bool = True):
    """The PC with the game, when Settings has 8 · Install put the stages there; None: this one. answers: it must."""
    from .remote.client import machine
    from .remote.installer import RemoteInstaller

    there = machine()
    if there is None:
        return None
    log(f"on {there.name} (Settings, The game on another PC)")
    installer = RemoteInstaller(there)
    if answers:
        installer.check_link()
    return installer


def cmd_install(args: argparse.Namespace) -> None:
    from . import install
    from .core.stage import project_dir, read_location
    from .install import project
    from .install.installer import Project
    from .remote.installer import check_name

    def make(log):
        pid, ids, every = _chosen(args)
        there = _other_pc(log)
        read = {sid: install.read_stage(sid) for sid in every}  # the menu's info box is of all the project's stages
        todo = []
        for sid in ids:
            try:
                one = project.to_install(pid, [(sid, sid)], read)
                if there is not None:
                    check_name(sid)
                todo += one
            except RuntimeError as e:
                if not args.all:
                    raise
                log(f"left out: {e}")
        if not todo:
            raise RuntimeError(f"{pid}: no stage to install: build one first")
        loc = project.location(read_location(project_dir(pid)) or {"id": pid})
        loc["lat"] = next((round(st.line[0][1], 4) for st, _ in read.values() if st is not None), None)
        whole = Project(loc, [(sid, sid) for sid in every])
        if there is not None:
            return there.install_job(whole, [sid for sid, _, _ in todo], log)
        return install.install_job(todo, whole.options(read), log=log)

    _run_job(make, args.json)


NOT_READ = {  # game_textures.Found.why, said
    "game": "the game was not found",
    "prepare": "8 · Install has to get the builder ready for this version of the game first",
    "noAnswer": "the PC with the game does not answer",
    "unpaired": "this app is no longer paired with the PC with the game",
    "version": "the PC with the game has another version of the app",
}


def cmd_game_files(args: argparse.Namespace) -> None:
    from .install.installer import Installer

    def log(line: str) -> None:
        print(line, file=sys.stderr, flush=True)

    try:
        installer = _other_pc(log, answers=args.action == "find") or Installer()  # what is kept here needs no answer
        if args.action == "find":
            with redirect_stdout(sys.stderr):  # what the reading says is not a result
                found = installer.find_files(" ".join(args.what))
            for name, size in found.files:
                print(f"{name}\t{size}")
            if found.total > len(found.files):
                log(f"the first {len(found.files)} of {found.total}: add a word")
        else:
            with redirect_stdout(sys.stderr):
                found = installer.game_textures(args.what)
            for path, file in found.files.items():
                if args.out:
                    to = Path(args.out) / (path.strip("/") + ("" if file.suffix in (".raw", ".json") else file.suffix))
                    to.parent.mkdir(parents=True, exist_ok=True)
                    file = shutil.copyfile(file, to)
                print(f"{path}\t{file}")
            for path in args.what:
                if path not in found.files:
                    log(f"not read: {path}")
    except (RuntimeError, ValueError, OSError) as e:
        log(str(e))
        raise SystemExit(1) from None
    if found.why:
        log(found.detail or NOT_READ.get(found.why, found.why))
    if found.why if args.action == "find" else not set(args.what) <= set(found.files):
        raise SystemExit(1)


def cmd_uninstall(args: argparse.Namespace) -> None:
    from . import install
    from .install.installer import Project
    from .remote.installer import check_name

    def make(log):
        pid, ids, _ = _chosen(args)
        there = _other_pc(log)
        chosen = {sid: install.acr_id(pid, sid) for sid in ids}
        if there is not None:
            whole = Project({"id": pid}, [(sid, sid) for sid in ids])
            has = there.recorded(whole)
            for sid in sorted(has):
                try:
                    check_name(sid)
                except RuntimeError as e:
                    if not args.all or len(has) == 1:
                        raise
                    log(f"left out: {e}")
                    has.remove(sid)
            out = [sid for sid in ids if sid not in has]
        else:
            has = {i.lower() for i in install.read_state().get("ids") or []}
            out = [sid for sid, acr in chosen.items() if acr.lower() not in has]
        if out and (not args.all or len(out) == len(ids)):
            raise RuntimeError(f"not installed: {', '.join(out)}")
        if there is not None:
            return there.uninstall_job(whole, [sid for sid in ids if sid not in out], log)
        return install.uninstall_job([acr for sid, acr in chosen.items() if sid not in out], log=log)

    _run_job(make, args.json)


def _author_key(signing) -> None:
    """Make the author's key, or unlock it: the password is asked for in a terminal only."""
    from getpass import getpass

    ask = sys.stdin.isatty()
    if signing.has_key():
        if not ask:
            sys.exit("the author's key has a password: run this in a terminal, which asks for it")
        signing.unlock(getpass("Password of your key: "))
        return
    if signing.missing():
        signing.ensure_key()  # says that it is gone
    password = getpass("A password for your new key (empty: none): ") if ask else ""
    if password and getpass("The same again: ") != password:
        sys.exit("the two passwords are not the same: no key was made")
    signing.ensure_key(password)


def cmd_pack(args):
    from .core import signing
    from .core.stage import is_project, project_dir
    from .export import stage_pack

    project = project_dir(args.project)
    if not is_project(project):
        sys.exit(f"no project {args.project!r}")
    try:
        if signing.locked() or not signing.has_key():
            _author_key(signing)
        if args.key_backup:
            print(
                f"the author's key: {signing.backup(args.key_backup)}. Never share it: whoever has it can sign as you"
            )
        found = stage_pack.plan(project)
        ids = {s["folder"]: s["id"] for s in found["stages"]}
        unknown = [s for s in args.stages if s not in ids]
        if unknown:
            sys.exit(f"no stage {', '.join(unknown)} in {args.project}: {', '.join(ids)}")
        for s in found["stages"]:
            if s["problem"] and not args.stages:
                print(f"left out: {s['name']}: {s['problem']['text']}")
        chosen = [ids[s] for s in args.stages] or [s["id"] for s in found["stages"] if not s["problem"]]
        r = stage_pack.export(project, chosen, args.out, email=args.email, access=args.access or found["access"])
    except ValueError as e:
        sys.exit(str(e))
    for p in r["private"]:
        print(f"left out: {p}: a private picture")
    print(f"{r['path']}: {r['bytes'] / 1e6:.1f} MB{', there already' if r['same'] else ''}\nSHA-256 {r['sha256']}")
    if not signing.backed_up():
        print(
            "Your key has no backup: without it you cannot update your stages on the hub from another PC (--key-backup FILE)"
        )


def cmd_stage_ir(args: argparse.Namespace) -> None:
    from .export.stage_ir import export_all, export_stage_ir, longest_fitting_section

    stage = load_stage(args.stage)
    if args.from_m is None and args.to_m is None and not args.fit_host and not args.id:
        for p in export_all(stage):  # every configured variant
            print(f"wrote {p}")
        return
    a, b = args.from_m, args.to_m
    if args.fit_host:
        a, b = longest_fitting_section(stage)
        print(f"longest section fitting the host level: {a:.0f}-{b:.0f} m")
    print(f"wrote {export_stage_ir(stage, a, b, args.id)}")


def cmd_preview(args: argparse.Namespace) -> None:
    from .preview import render_preview

    st = load_stage(args.stage)
    print(f"wrote {render_preview(st.area, waypoints=[st.line[0], st.line[-1]])}")


def cmd_sources(args: argparse.Namespace) -> None:
    for p in registry.providers(args.kind):
        i = p.info
        print(f"{i.kind:8} {i.id:14} {i.title}")
        print(f"{'':23} coverage: {i.coverage} | licence: {i.licence}")


def cmd_codriver_voice(args: argparse.Namespace) -> None:
    from . import codriver

    game = codriver.find_game(args.game)
    if game is None:
        raise SystemExit("Assetto Corsa Rally not found: give its folder with --game (or set ACRMG_ACR_DIR)")
    print(f"game: {game}")
    if args.list:
        print(codriver.extract(game, list_only=True), end="")
        return
    print(f"extracting voices {args.voices} into {codriver.CODRIVER_DIR} (about a minute; the bank is ~390 MB) ...")
    print(codriver.extract(game, args.voices).splitlines()[-1])


def cmd_tts_voice(args: argparse.Namespace) -> None:
    from . import tts

    try:
        import piper  # noqa: F401
    except ImportError:
        raise SystemExit("needs piper-tts (Linux): uv run --extra gui acr-map-generator tts-voice") from None
    if args.list:
        print("\n".join(tts.available()))
        return
    voices = args.voices or list(tts.DEFAULT_VOICES)
    print(f"fetching {', '.join(voices)} into {tts.TTS_DIR} (about 60 MB each) ...")
    fetched = tts.download(voices)
    print(f"fetched: {', '.join(fetched) or 'none (all there already)'}")
    for v in tts.installed():
        print(f"  {v['name']} ({v['lang']})")


def main() -> None:
    ap = argparse.ArgumentParser(prog="acr-map-generator", description="Rally stages for ACR from open geodata.")
    ap.add_argument(
        "--remote",
        action="store_true",
        help="remote mode, on the PC with the game: installs the stages that the app on another PC sends",
    )
    ap.add_argument("--port", type=int, help="with --remote: the port it listens on")
    ap.add_argument(
        "--regenerate-pairing-key",
        action="store_true",
        help="with --remote: a new pairing key in place of the one kept; the apps already paired stay paired",
    )
    ap.add_argument(
        "--refresh-game-data",
        action="store_true",
        help="with --remote: read the game's mappings and extract its base files again, even when they look up to date",
    )
    ap.add_argument(
        "--game", dest="game_dir", metavar="DIR", help="with --remote: the game's folder, kept for the next times"
    )
    ap.add_argument(
        "--work",
        dest="work_dir",
        metavar="DIR",
        help="with --remote: the builder's work folder, on the game's drive, kept as well",
    )
    sub = ap.add_subparsers(dest="command")
    steps = [s.name for s in pipeline.STEPS]

    p = sub.add_parser("new", help="a new project (with --name and --country), or an empty stage in one")
    p.add_argument("id", help="the project's id, e.g. la_fauge; or a stage's: <project>_<stage>, e.g. la_fauge_ss4")
    p.add_argument("--name", help="a new project's name, as the game's menu shows it")
    p.add_argument("--country", help="a new project's country (ISO, two letters, e.g. FR)")
    p.add_argument("--location", help="a new stage's project, when the id alone does not tell it")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser(
        "import-route", help="a stage's route, timing and surfaces from a GPX / KML / KMZ / GeoJSON file"
    )
    p.add_argument(
        "args",
        nargs="+",
        metavar="[ID] FILE",
        help="stage id and route file (.kml, .kmz, .gpx, .geojson); with --all only the file",
    )
    p.add_argument("--all", action="store_true", help="every stage of the file (one per folder), as <location>_<code>")
    p.add_argument("--location", help="location name for new stage files (default with --all: the file's own name)")
    p.add_argument("--prefix", help="with --all: stage id prefix (default: the location name as an id)")
    p.add_argument("--country", help="ISO country for new stage files (default: from the position where possible)")
    g = p.add_mutually_exclusive_group()
    g.add_argument(
        "--pick", "--line", dest="pick", help="stage line when the file has several: stage code, name or number"
    )
    g.add_argument("--points", action="store_true", help="follow the file's points in order instead of a line")
    p.add_argument("--reverse", action="store_true", help="drive the line the other way")
    p.add_argument(
        "--surface",
        choices=SURFACE_NAMES,
        help="one surface for the whole stage when the file has no surface placemark (default: from OSM)",
    )
    p.add_argument(
        "--gravel",
        choices=[n for n in SURFACE_NAMES if n.startswith("Gravel")],
        default="GravelHard",
        help="surface for unpaved roads when the surfaces come from OSM (default GravelHard)",
    )
    p.add_argument(
        "--crs",
        help="working CRS, e.g. EPSG:2154, also of a stage that exists (default: its own, or its country's for a new one)",
    )
    p.add_argument("--roads", help="OSM roads GeoJSON in the working CRS instead of fetching (offline)")
    p.add_argument("--dry-run", action="store_true", help="print the stage file instead of writing it")
    p.set_defaults(func=cmd_import_route)

    p = sub.add_parser("validate", help="check a stage file")
    p.add_argument("stage")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("build", help="run every out-of-date step for a stage")
    p.add_argument("stage")
    p.add_argument("--to", action="append", choices=steps, help="stop after this step (with what it needs)")
    p.add_argument("--only", action="append", choices=steps, help="run just this step, even if up to date")
    p.add_argument("--force", action="store_true", help="rebuild every step even if up to date")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("status", help="per-step state of a stage")
    p.add_argument("stage")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("list", help="all stages and how far they are built")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    for name, func, what in (
        ("install", cmd_install, "put built stages in the game, as the app's 8 · Install (the game must be closed)"),
        ("uninstall", cmd_uninstall, "take stages out of the game (the others stay)"),
    ):
        p = sub.add_parser(name, help=what)
        p.add_argument("names", nargs="+", metavar="NAME", help="stage ids of one project (with --all: the project)")
        p.add_argument("--all", action="store_true", help="all the stages of the project")
        p.add_argument("--json", action="store_true", help="the result as JSON on stdout, the log on stderr")
        p.set_defaults(func=func)

    p = sub.add_parser("pack", help="write a stage pack (.acrmgpack): a location with its built stages, to share")
    p.add_argument("project", help="the project's folder name")
    p.add_argument("stages", nargs="*", help="the stages' folder names, e.g. ss1 (default: all that are ready)")
    p.add_argument("--out", type=Path, default=Path("."), help="the folder to write it in (default: this one)")
    p.add_argument("--email", action="store_true", help="with the author's email (default: without)")
    p.add_argument(
        "--access",
        choices=("free", "supporter"),
        help="whom ACRMG Hub gives it to: everyone, or those who support ACRMG (default: as last time, at first free)",
    )
    p.add_argument("--key-backup", type=Path, metavar="FILE", help="save a backup of the author's key there too")
    p.set_defaults(func=cmd_pack)

    p = sub.add_parser("stage-ir", help="one-off Stage IR export (sections) outside the configured variants")
    p.add_argument("stage")
    p.add_argument("--from-m", type=float, help="section start (m along the stage)")
    p.add_argument("--to-m", type=float, help="section finish (m along the stage)")
    p.add_argument("--fit-host", action="store_true", help="longest section that fits the host level")
    p.add_argument("--id", help="IR id")
    p.set_defaults(func=cmd_stage_ir)

    p = sub.add_parser("preview", help="hillshade PNG with roads, route and centreline")
    p.add_argument("stage")
    p.set_defaults(func=cmd_preview)

    p = sub.add_parser(
        "codriver-voice",
        help="extract the co-driver's recorded calls from your Assetto Corsa Rally install (for the app's 3D drive)",
    )
    p.add_argument("--game", help="the game's folder (found in the Steam libraries if not given)")
    p.add_argument("--voices", default="3,4,5", help="voices to extract (default: the English ones, 3,4,5), or all")
    p.add_argument("--list", action="store_true", help="only list the voices in the bank")
    p.set_defaults(func=cmd_codriver_voice)

    p = sub.add_parser(
        "tts-voice",
        help="fetch Piper voices for the co-driver in the app's 3D drive on Linux (into tts/ in the app data folder)",
    )
    p.add_argument(
        "voices",
        nargs="*",
        help="voices, e.g. en_GB-cori-high (default: en_GB-northern_english_male-medium); each under its model card's licence",
    )
    p.add_argument("--list", action="store_true", help="only list the English voices Piper has")
    p.set_defaults(func=cmd_tts_voice)

    p = sub.add_parser(
        "game-files",
        help="files of the installed game, here or on the PC with the game: find them by name, extract them",
        description="find WORD...: the files of the game with each of these words in their path (* and ? allowed), with "
        "their bytes. extract PATH...: a package (/Game/...) as the 3D view has it, a texture as .dds, a mesh or a material as "
        ".model; /Game/....json: all that is read in it; any other path, as acr/Content/....uasset: its bytes. They are "
        "kept in the app data folder. They are the game's: for yourself only.",
    )
    p.add_argument("action", choices=("find", "extract"))
    p.add_argument("what", nargs="+", metavar="WORD or PATH")
    p.add_argument(
        "--out", metavar="DIR", help="with extract: copy them there too, in the folders they have in the game"
    )
    p.set_defaults(func=cmd_game_files)

    p = sub.add_parser("sources", help="list data providers")
    p.add_argument("kind", nargs="?", choices=registry.KINDS)
    p.set_defaults(func=cmd_sources)

    args = ap.parse_args()
    if args.remote:
        from . import remote
        from .remote import server

        if args.command:
            ap.error("--remote goes alone")
        from .install import folders

        try:
            if args.game_dir:
                folders.set_game_dir(args.game_dir)
            if args.work_dir:
                folders.set_work_dir(args.work_dir)
        except (ValueError, RuntimeError, OSError) as e:
            ap.error(str(e))
        return server.main(
            args.port or remote.PORT, new_key=args.regenerate_pairing_key, refresh=args.refresh_game_data
        )
    for option, given in (
        ("--regenerate-pairing-key", args.regenerate_pairing_key),
        ("--refresh-game-data", args.refresh_game_data),
        ("--game", args.game_dir),
        ("--work", args.work_dir),
    ):
        if given:
            ap.error(f"{option} goes with --remote")
    if not args.command:
        ap.error("a command is needed, or --remote")
    migrate_old_work()
    if getattr(args, "stage", None) is not None and stage_path(args.stage) is None:
        sys.exit(f"no stage {args.stage!r} (see: acr-map-generator list)")
    try:
        args.func(args)
    except StageError as e:  # a stage file that does not load: it says what is wrong
        sys.exit(str(e))


def migrate_old_work() -> None:
    """0.2.0 work in the source tree (locations/, data/, out/, local/) moved into projects, once (core/migrate.py)."""
    from .core import migrate

    if migrate.needed():
        migrate.migrate_all()
