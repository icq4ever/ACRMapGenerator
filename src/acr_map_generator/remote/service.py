"""What a paired app can ask of the PC with the game: the calls in CALLS, and no other. An app reaches its own copies only,
and takes out of the game only stages installed from them, or whose Stage IR is gone. It never gives a command, nor a path
out of its copies."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO

from ..core import stage as stage_mod
from ..install import folders, game_textures, jobs, needs, status
from ..install.installer import Installer, Project
from ..install.jobs import InstallJob
from ..install.project import location as located
from . import copies, files, identity

ACR_ID = re.compile(r"[A-Za-z0-9_]{1,200}")
HERE = {"id": "", "name": "this PC"}  # in the place of an app, for what remote mode does by itself
PREPARING = "the PC with the game is getting ready (its console says how far): try again once it is done"
DESCRIPTION_MOST = 20_000  # characters of the menu's info box


@dataclass(frozen=True)
class _Asked:
    id: str  # chosen by the app: the same one asked for again is the same job
    job: InstallJob
    lines: list[str]  # its log


class Service:
    def __init__(self, log: Callable[[str], None]):
        self._print = log
        self._installer = Installer()
        self._lock = threading.RLock()  # the copies, and the start of a job
        # the running or last job and its app, in one: read without the lock, which is held while whole Stage IRs are read
        self._now: tuple[InstallJob | None, dict] = (None, {})
        self._last: dict[str, _Asked] = {}  # each app's last job: read once it is done, whatever another app did since

    @property
    def job(self):
        return self._now[0]

    # --- getting ready: the game's mappings and its base files ---

    @property
    def preparing(self) -> bool:
        job, of = self._now
        return of is HERE and bool(job and job.running)

    def prepare(self, again: bool = False) -> bool:
        """Make in the background what an install needs of the game's files and is missing, or of another version of
        the game; False when there is nothing to make. again: all of it, whatever is there."""
        with self._lock:
            if self.job and self.job.running:
                raise RuntimeError("an install is running: wait until it is done")
            fixes = needs.to_prepare(needs.requirements(), again)
            if not fixes:
                return False
            job = jobs.prepare_job(fixes, self._print)
            if "mappings" in fixes:
                self._print("Reading the game's mappings: the game opens, then closes by itself. Leave it alone")
            job.start()
            self._now = job, HERE
        threading.Thread(target=self._prepared, args=(job,), daemon=True).start()
        return True

    def _prepared(self, job: InstallJob) -> None:
        job.wait()
        if job.state == "done":
            self._print("Ready to install")
        elif job.state == "failed":
            self._print("Not ready: the next install tries again, and so does --refresh-game-data")

    def call(self, name: str, app: dict, args: dict):
        if name not in CALLS:
            raise ValueError(f"{name!r}: not something remote mode does")
        return CALLS[name](self, app, args)

    # --- the copies ---

    def _copies(self, app: dict) -> copies.Copies:
        work = folders.require_work()
        return copies.Copies(copies.root(work) / app["id"])

    def held(self, app: dict, args: dict) -> dict:
        """The stages whose Stage IR is in the project's copy; {} without a copy."""
        try:
            c = self._copies(app)
        except RuntimeError:  # no work folder yet: the requirements say so
            return {}
        project = c.project(_text(args, "project"))
        return {"stages": c.held(project.name)} if stage_mod.is_project(project) else {}

    def compare(self, app: dict, args: dict) -> dict:
        project, digests, irs, stages = _files(args)
        c = self._copies(app)
        with self._lock:
            diff = c.compare(project, digests, irs, stages)
            return {**diff, "send": c.to_send(digests, diff["missing"]), "free": c.free()}

    def take(self, app: dict, sha: str, size: int, source: BinaryIO) -> None:
        self._copies(app).take(sha, size, source)

    def commit(self, app: dict, args: dict) -> dict:
        project, digests, irs, stages = _files(args)
        with self._lock:
            self._copies(app).commit(project, digests, irs, stages, app["name"])
        return {}

    def _project(self, app: dict, args: dict, none: bool = False) -> tuple[Path, Project]:
        """The copy's folder of projects, and the project in it as step 8 takes it, its stages by their id.
        none: whether it may have no stage."""
        c = self._copies(app)
        folder = c.project(_text(args, "project"))
        location = stage_mod.read_location(folder)
        if location is None:
            raise RuntimeError("the project has no copy on the PC with the game")
        stages = [] if none and args.get("stages") == [] else _ids(args, "stages")
        if not all(s.startswith(f"{folder.name}_") for s in stages):
            raise ValueError("stages: not the project's")
        description = args.get("description")
        if description is not None and (not isinstance(description, str) or len(description) > DESCRIPTION_MOST):
            raise ValueError("description: not a text")
        lat = args.get("lat")  # where the project's first stage starts: its weather may go by it (weather.auto_region)
        if lat is not None and not (type(lat) in (int, float) and -90 <= lat <= 90):
            raise ValueError("lat: not a latitude")
        with stage_mod.projects_in(c.folder):
            return c.folder, Project({**located(location), "lat": lat}, [(s, s) for s in stages], description)

    # --- step 8 ---

    def states(self, app: dict, args: dict) -> dict:
        """Installer.states of the project's copy; without one, of the PC only. A stage of the same ACR id installed from
        elsewhere is not this project's: not installed, taken: whose it is."""
        if not args.get("project"):
            return self._ready_rows(self._installer.states(None))
        folder, project = self._project(app, args, none=True)
        with stage_mod.projects_in(folder), self._lock:
            out = self._installer.states(project)
        for row in out["stages"].values():
            whose = self._taken(row["acr_id"], folder)
            if whose:
                row.update(state="none", taken=whose)
        return self._ready_rows(out)

    def _ready_rows(self, out: dict) -> dict:
        """The requirements with what is made here without being asked: it holds no install up."""
        rows = []
        for r in out["requirements"]:
            if r["key"] in needs.FIXED_BY and not r["ok"]:
                fix = needs.FIXED_BY[r["key"]]
                r = {**r, "ok": True, "detail": "made at the next install", "say": {"key": f"install.req.later.{fix}"}}
            elif r["key"] == "closed" and self.preparing:
                r = {**r, "ok": False, "title": "Getting ready", "key": "preparing", "again": True}
                r["detail"] = "it reads the game's files, and may open the game: wait until it is done"
                r["say"] = {"key": "install.req.preparing.wait"}
            rows.append(r)
        return {**out, "requirements": rows}

    def _taken(self, acr: str, folder: Path) -> str | None:
        """Whose stage has this ACR id in the game, None when it is free or from this folder of copies."""
        work = folders.require_work()
        ir = status.spec_ir(acr, work)
        if ir is None or ir.is_relative_to(folder.resolve()) or not (ir / "stage.json").is_file():
            return None
        machine = copies.machine_of(ir, work)
        return f"a project of {machine}" if machine else "a project of the PC with the game"

    def taken(self, app: dict, args: dict) -> dict:
        """Of these ACR ids, those in the game that are not this app's: whose each is."""
        ids = args.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) and ACR_ID.fullmatch(i) for i in ids):
            raise ValueError("ids: not a list of names")
        work = folders.work_dir()
        if work is None:
            return {}
        folder = copies.root(work) / app["id"]
        return {i: whose for i in ids if (whose := self._taken(i, folder))}

    def recorded(self, app: dict, args: dict) -> dict:
        """Of these ACR ids, this app's that the last install put in the game, as uninstall takes them out: their files in
        ~mods may be gone."""
        taken = self.taken(app, args)
        there = status.read_state().get("ids") or []  # as written: two stages' ids can differ by case only (jobs.clash)
        return {"ids": [i for i in args["ids"] if i in there and i not in taken]}

    def _own(self, project: Project, folder: Path) -> None:
        for _, sid in project.stages:
            whose = self._taken(project.acr_id(sid), folder)
            if whose:
                raise RuntimeError(f"{sid}: its ACR id ({project.acr_id(sid)}) is taken by {whose}: rename one of them")

    def install(self, app: dict, args: dict) -> dict:
        def job(log):
            folder, project = self._project(app, {**args, "stages": args.get("all")})
            wanted = _ids(args, "stages")
            with stage_mod.projects_in(folder):
                self._own(Project(project.location, [(s, s) for s in wanted]), folder)
                return self._installer.install_job(project, wanted, log, prepare=True), folder

        return self._start(app, args, job)

    def uninstall(self, app: dict, args: dict) -> dict:
        def job(log):
            folder, project = self._project(app, args)
            self._own(project, folder)
            return self._installer.uninstall_job(project, [s for s, _ in project.stages], log), folder

        return self._start(app, args, job)

    def uninstall_lost(self, app: dict, args: dict) -> dict:
        ids = args.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise ValueError("ids: not a list of names")
        return self._start(app, args, lambda log: (self._installer.uninstall_lost_job(ids, log), None))

    def check(self, app: dict, args: dict) -> dict:
        return self._start(app, args, lambda log: (self._installer.check_job(log), None))

    # --- Test play ---

    def play_offered(self, app: dict, args: dict) -> dict:
        folder, project = self._project(app, args)
        self._own(project, folder)
        return self._installer.play_offered(project, project.stages[0][0])

    def cars(self, app: dict, args: dict) -> dict:
        return {"cars": self._installer.read_cars()}

    def textures(self, app: dict, args: dict) -> dict:
        """Files of the game, any of them (game_textures.WANTED), read from it when they are not kept here: each as
        game_textures.entries has it, to ask for its content (texture); and `why`, as game_textures.Found."""
        wanted = args.get("wanted")
        if not isinstance(wanted, list) or not all(isinstance(p, str) for p in wanted):
            raise ValueError("wanted: not a list of files")
        found = self._installer.game_textures(wanted)
        return {"textures": game_textures.entries(wanted), "why": found.why, "detail": found.detail}

    def texture(self, sha: str) -> Path | None:
        """The file of the game kept here with this content: for GET /texture/<SHA-256>."""
        return game_textures.by_sha(sha)

    def find_files(self, app: dict, args: dict) -> dict:
        return asdict(self._installer.find_files(_text(args, "text")))

    def play(self, app: dict, args: dict) -> dict:
        """Open the game here at a stage of the app's. The choice is cleaned as the window's is (play.clean_choice)."""
        choice = args.get("choice")
        if not isinstance(choice, dict):
            raise ValueError("choice: not a session")

        def job(log):
            folder, project = self._project(app, args)
            self._own(project, folder)
            return self._installer.play_job(project, project.stages[0][0], choice, log), folder

        return self._start(app, args, job)

    def _start(self, app: dict, args: dict, make) -> dict:
        ident = _text(args, "job")
        with self._lock:
            last = self._last.get(app["id"])
            if last and last.id == ident:
                return self.status(app, {})  # asked again: the answer was lost
            if self.preparing:
                raise RuntimeError(PREPARING)
            running, of = self._now
            if running and running.running:
                raise RuntimeError(f"an install of {of['name']} is running: wait until it is done")
            lines: list[str] = []

            def log(line: str) -> None:
                lines.append(line)
                self._print(line)

            job, folder = make(log)
            self._print(f"{app['name']}: {job.kind}")
            if folder is None:
                job.start()
            else:
                with stage_mod.projects_in(folder):
                    job.start()
            self._last[app["id"]] = _Asked(ident, job, lines)
            self._now = job, app
        return self.status(app, {})

    def status(self, app: dict, args: dict) -> dict:
        """This app's running or last job: its id, its snapshot, its log's lines from `since` and their count. While
        another app's runs: busy, that app's name."""
        job, of = self._now
        last = self._last.get(app["id"])
        busy = {"busy": of["name"]} if job and job.running and of["id"] != app["id"] else {}
        if last is None:
            return busy
        since = args.get("since", 0)
        snapshot = last.job.snapshot()  # before the lines: the last ones are there once it is done
        end = len(last.lines)
        if type(since) is not int or not 0 <= since <= end:
            since = 0
        return {**busy, "id": last.id, "job": snapshot, "lines": last.lines[since:end], "next": end}

    def cancel(self, app: dict, args: dict) -> dict:
        last = self._last.get(app["id"])
        if last and last.job.running:
            last.job.cancel()
        return {}

    def spec(self, app: dict, args: dict) -> dict:
        folder, project = self._project(app, args)
        with stage_mod.projects_in(folder):
            return self._installer.spec(project, project.stages[0][0])

    def game_running(self, app: dict, args: dict) -> dict:
        return {"running": self._installer.game_running()}

    def here(self, app: dict, args: dict) -> dict:
        """Nothing but an answer: remote mode runs, and the app is paired. preparing: why it does not install yet."""
        return {"preparing": PREPARING} if self.preparing else {}

    def unpair(self, app: dict, args: dict) -> dict:
        """The app forgets this PC. Its copies and its stages in the game stay."""
        identity.unpair(app["id"])
        return {}


CALLS = {
    "held": Service.held,
    "compare": Service.compare,
    "commit": Service.commit,
    "states": Service.states,
    "taken": Service.taken,
    "recorded": Service.recorded,
    "install": Service.install,
    "uninstall": Service.uninstall,
    "uninstall_lost": Service.uninstall_lost,
    "check": Service.check,
    "play_offered": Service.play_offered,
    "cars": Service.cars,
    "textures": Service.textures,
    "find_files": Service.find_files,
    "play": Service.play,
    "here": Service.here,
    "status": Service.status,
    "cancel": Service.cancel,
    "spec": Service.spec,
    "game_running": Service.game_running,
    "unpair": Service.unpair,
}


def _text(args: dict, key: str) -> str:
    v = args.get(key)
    if not isinstance(v, str) or not v or len(v) > 200:
        raise ValueError(f"{key}: not a name")
    return v


def _ids(args: dict, key: str) -> list[str]:
    v = args.get(key)
    if not isinstance(v, list) or not v or not all(files.is_stage_id(s) for s in v):
        raise ValueError(f"{key}: not a list of stages")
    return v


def _files(args: dict) -> tuple[str, files.Digests, list[str], list[str]]:
    project = _text(args, "project")
    irs, stages = args.get("irs"), args.get("stages")
    if not all(isinstance(v, list) and all(files.is_id(s) for s in v) for v in (irs, stages)):
        raise ValueError("irs, stages: not lists of stages")
    return project, files.checked(project, args.get("files")), irs, stages
