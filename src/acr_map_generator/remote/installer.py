"""Step 8 with the game on another PC: RemoteInstaller has the calls of install.installer.Installer. It sends that PC the
project's files that changed, has it do the work on its copy, and follows it."""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

from ..core import paths
from ..core import stage as stage_mod
from ..core.english import in_english
from ..export import menu_images
from ..install import game_textures, play, stage_spec, status
from ..install.installer import Project
from ..job import Cancelled, Job, check_cancelled
from . import files
from .client import CALL_S, LONG_S, Link, Machine, NoAnswer, NotPaired, differs

POLL_S = 1.0
SILENT_S = 10.0  # the game not asked about after no answer
AGAIN_S = 3.0  # between two tries while the PC does not answer
TEXTURES_S = 600.0  # the PC with the game may have to build the tool that reads them first
IR_CHANGED = "the Stage IR was built again"


class RemoteInstaller:
    remote = True

    def __init__(self, machine: Machine):
        self._link = Link(machine)
        self._hashes = files.Hashes(paths.cache_dir() / "remote" / "hashes.json")
        self._sending = threading.Lock()  # one transfer at a time: a commit makes the whole copy what it was given
        self._good = False  # it answered last time, and is of this version
        self._cars: list[dict] = play.CARS  # of the game there, once asked
        self._silent = 0.0  # until when it is not asked whether the game runs

    @property
    def machine(self) -> Machine:
        return self._link.machine

    # --- what is installed ---

    def states(self, project: Project | None) -> dict:
        """Installer.states of the PC with the game, for the project as it is here. That PC off, no longer paired or of
        another version: only that is missing, and the stages' state is "unknown"."""
        self._good = False
        out: dict = {"requirements": [], "lost": [], "remote": {"name": self.machine.name}}
        theirs: dict = {}
        changed: set[str] = set()
        try:
            other = differs(self._link.hello())
            if other:
                out["requirements"] = [self._row(True), _version_row(self.machine, other)]
            else:
                theirs, changed = self._ask_states(project)
                self._good = True
                out["requirements"] = [self._row(True), *map(_elsewhere, theirs["requirements"])]
                out["lost"] = theirs["lost"]
        except NotPaired:
            out["requirements"] = [self._row(False, "unpaired")]
        except NoAnswer:
            out["requirements"] = [self._row(False, "noAnswer")]
        except RuntimeError as e:
            out["requirements"] = [self._row(True), _failed_row(in_english(str(e)))]
        except (OSError, ValueError) as e:  # here: a file that a Build is writing, a name that cannot be sent
            out["requirements"] = [self._row(True), _files_row(in_english(str(e)))]
        if project is not None:
            read = project.read()
            options = project.options(read)
            rows = status.stage_states(project.stages, project.id, options, read, here=False)
            for label, sid in project.stages:
                _merge(rows[label], (theirs.get("stages") or {}).get(sid), self._good, sid in changed)
            out["stages"] = rows
            out["location"] = status.menu_location(project.location, options, rows)
            out["edge_posts"] = options["edge_posts"]
        return out

    def _ask_states(self, project: Project | None) -> tuple[dict, set[str]]:
        """That PC's states, and the stages (ids) whose Stage IR here is not the one in its copy. The copy's other files
        are made the project's first: they are small, and say what is out of date."""
        folder = _saved(project)
        held = self._link.call("held", project=project.id).get("stages") if folder else None
        if held is None:
            theirs = self._link.call("states", timeout=LONG_S)
            theirs["stages"] = {k: {"taken": v} for k, v in self._taken(project).items()}
            return theirs, set()
        read = project.read()
        irs = {}
        for _, sid in project.stages:
            stage = read[sid][0]
            ir = stage_spec.ir_folder(stage) if stage is not None else None
            if ir is not None and stage.path.parent.name in held:
                irs[stage.path.parent.name] = ir
        small = self._digests(folder, {})
        diff = self._compare(folder, {**small, **self._digests(folder, irs, only_irs=True)}, list(irs))
        old = [*diff["missing"], *diff["stale"]]
        if any(files.ir_of(rel) not in irs for rel in old) and self._sending.acquire(blocking=False):
            try:
                if not self._job_there():
                    self._send(folder, small, [], lambda sent, total: None)
            except NotPaired:
                raise
            except RuntimeError:  # an install from its own window: its copy stays as it is for now
                pass
            finally:
                self._sending.release()
        theirs = self._link.call(
            "states",
            timeout=LONG_S,
            project=project.id,
            stages=[sid for _, sid in project.stages if files.is_stage_id(sid)],
            description=project.options(read)["description"],
            lat=project.location.get("lat"),
        )
        return theirs, {f"{project.id}_{s}" for rel in old if (s := files.ir_of(rel))}

    def _taken(self, project: Project | None) -> dict[str, str]:
        """The stages (ids) whose name in the game is another project's there: whose."""
        ids = {project.acr_id(k): sid for k, sid in project.stages} if project else {}
        if not ids:
            return {}
        return {ids[a]: whose for a, whose in self._link.call("taken", ids=list(ids)).items() if a in ids}

    def recorded(self, project: Project) -> set[str]:
        """The stages (ids) of the project that the last install there put in the game."""
        ids = {project.acr_id(k): sid for k, sid in project.stages}
        return {ids[a] for a in self._link.call("recorded", ids=list(ids)).get("ids") or [] if a in ids}

    def check_link(self) -> None:
        """Raise when that PC cannot be asked: off, no longer paired or of another version."""
        try:
            self._same_version()
        except NotPaired:
            raise RuntimeError(self._row(False, "unpaired")["detail"]) from None
        except NoAnswer:
            raise RuntimeError(self._row(False, "noAnswer")["detail"]) from None

    def _job_there(self) -> bool:
        s = self._link.call("status")
        return bool(s.get("busy") or (s.get("job") or {}).get("running"))

    def _row(self, ok: bool, why: str = "") -> dict:
        """The PC with the game, as a requirement."""
        m = self.machine
        detail = {
            "": f"{m.name} ({m.where})",
            "noAnswer": f"{m.name} does not answer at {m.where}: is it on, and in remote mode?",
            "unpaired": f"{m.name} is no longer paired with this app: pair again in Settings",
        }[why]
        row = {"key": "remote", "ok": ok, "title": "The PC with the game", "detail": detail}
        if why:
            row["say"] = {"key": f"install.req.remote.{why}", "name": m.name, "where": m.where}
            row["again"] = why == "noAnswer"
            row["settings"] = True
        return row

    # --- sending the project ---

    def _digests(self, folder: Path, irs: dict[str, Path], only_irs: bool = False) -> files.Digests:
        local = menu_images.LOCAL / "locations" / folder.name
        found = {} if only_irs else files.light(folder, local)
        for ir in irs.values():
            found.update(files.stage_ir(folder, ir))
        out = self._hashes.digests(found)
        self._hashes.save()
        return out

    def _compare(self, folder: Path, digests: files.Digests, irs: list[str]) -> dict:
        stages = files.stage_folders(folder)
        return self._link.call("compare", timeout=LONG_S, project=folder.name, files=digests, irs=irs, stages=stages)

    def _send(self, folder: Path, digests: files.Digests, irs: list[str], sent: Callable[[int, int], None]) -> int:
        """Make that PC's copy the project, but for the Stage IRs of its stages not in irs; the bytes sent."""
        diff = self._compare(folder, digests, irs)
        if not diff["missing"] and not diff["stale"]:
            return 0
        total, done = files.size(digests, diff["send"]), 0
        if total > diff["free"]:
            raise RuntimeError(
                f"no room on {self.machine.name}: {total / 1e9:.1f} GB to send, {diff['free'] / 1e9:.1f} GB left on the "
                "drive of the builder's work folder"
            )

        def more(n: int) -> None:
            nonlocal done
            check_cancelled()
            done = min(total, done + n)
            sent(done, total)

        local = menu_images.LOCAL / "locations" / folder.name
        for rel in diff["send"]:
            check_cancelled()
            private = rel.removeprefix(f"{files.COPIED_LOCAL}/")
            self._link.send(folder / rel if private == rel else local / private, digests[rel][1], digests[rel][0], more)
        stages = files.stage_folders(folder)
        self._link.call("commit", timeout=LONG_S, project=folder.name, files=digests, irs=irs, stages=stages)
        return total

    # --- the jobs ---

    def install_job(self, project: Project, labels: list[str], log) -> RemoteJob:
        read = project.read()
        todo = project.to_install(labels, read)
        for sid, _, _ in todo:
            check_name(sid)
        folder = _saved(project)
        if folder is None:
            raise RuntimeError("save the project first (Ctrl+S): the PC with the game gets a copy of it")
        irs = {read[sid][0].path.parent.name: ir for sid, ir, _ in todo}
        description = project.options(read)["description"]

        def begin(job: RemoteJob) -> dict:
            self._ready(Project(project.location, [(k, project.stage_id(k)) for k in labels]))
            with self._sending:
                digests = self._digests(folder, irs)
                total = self._send(folder, digests, list(irs), job.sent)
                log(f"  {total / 1e6:.0f} MB sent to {self.machine.name}" if total else "  nothing new to send")
                return self._start(
                    "install",
                    project=project.id,
                    stages=[sid for sid, _, _ in todo],
                    all=[sid for _, sid in project.stages if files.is_stage_id(sid)],
                    description=description,
                    lat=project.location.get("lat"),
                )

        return RemoteJob("install", self._link, log, begin, sends=True)

    def _ready(self, wanted: Project) -> None:
        """Raise what would stop the install there, before the files are sent."""
        self._same_version()
        for sid, whose in self._taken(wanted).items():
            raise RuntimeError(f"{sid}: its name in the game is taken by {whose}: rename one of them")
        preparing = self._link.call("here").get("preparing")
        if preparing:
            raise RuntimeError(preparing)
        if self._link.call("game_running").get("running"):
            raise RuntimeError(f"the game is running on {self.machine.name}: close it first")

    def uninstall_job(self, project: Project, labels: list[str], log) -> RemoteJob:
        stages = [project.stage_id(k) for k in labels]
        for sid in stages:
            check_name(sid)
        return self._job("uninstall", "uninstall", log, project=project.id, stages=stages)

    def uninstall_lost_job(self, ids: list[str], log) -> RemoteJob:
        return self._job("uninstall", "uninstall_lost", log, ids=ids)

    def check_job(self, log) -> RemoteJob:
        return self._job("check", "check", log)

    # --- Test play ---

    def play_offered(self, project: Project, label: str) -> dict:
        has = self._link.call("play_offered", timeout=LONG_S, project=project.id, stages=[project.stage_id(label)])
        self._cars = has["cars"]
        return has

    def cars(self) -> list[dict]:
        return self._cars

    def read_cars(self) -> list[dict]:
        self._cars = self._link.call("cars", timeout=LONG_S)["cars"]
        return self._cars

    # --- the files of the game ---

    def game_textures(self, wanted: list[str]) -> game_textures.Found:
        """Files of the game there, copied here when they are not kept or are of another build of it."""
        why = detail = ""
        link = Link(self.machine)  # of its own: a job's Cancel and progress go on during a reading there
        try:
            if differs(link.hello()):
                why = "version"
            else:
                for i in range(0, len(wanted), game_textures.BATCH):  # each copied as it is read there
                    batch = wanted[i : i + game_textures.BATCH]
                    try:
                        there = link.call("textures", timeout=TEXTURES_S, wanted=batch)
                        if there["why"] and not why:
                            why, detail = str(there["why"]), str(there["detail"])
                        self._copy_textures(link, there["textures"], batch)
                    except (NotPaired, NoAnswer):
                        raise
                    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as e:  # the other batches may do
                        if not why:
                            why, detail = "failed", str(e)
        except NotPaired:
            why = "unpaired"
        except NoAnswer:
            why = "noAnswer"
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as e:
            why, detail = "failed", str(e)
        finally:
            link.close()
        return game_textures.Found(game_textures.kept(wanted), why, detail)

    def find_files(self, text: str) -> game_textures.Names:
        link = Link(self.machine)
        try:
            return game_textures.Names(**link.call("find_files", timeout=TEXTURES_S, text=text))
        finally:
            link.close()

    def _copy_textures(self, link: Link, there: dict, wanted: list[str]) -> None:
        """Each is kept as it comes: a connection lost, or one that cannot be had, does not lose the others."""
        failed = None
        with game_textures.reading, game_textures.incoming() as tmp:
            game_textures.drop_damaged(wanted)
            have = game_textures.entries(wanted)
            for path in wanted:
                if path not in there or there[path] == have.get(path):
                    continue
                if not game_textures.is_entry(there[path]):
                    raise ValueError("not a file of the game")
                sha, size, game = there[path]
                file = Path(tmp) / "one"
                try:
                    link.fetch(sha, size, file)
                except (NotPaired, NoAnswer):
                    raise
                except RuntimeError as e:
                    failed = failed or e
                    continue
                game_textures.keep({path: (file, game)})
        if failed:
            raise failed

    def play_job(self, project: Project, label: str, choice: dict, log) -> RemoteJob:
        return self._job("play", "play", log, project=project.id, stages=[project.stage_id(label)], choice=choice)

    def _job(self, kind: str, call: str, log, **args) -> RemoteJob:
        return RemoteJob(kind, self._link, log, lambda job: self._start(call, **args))

    def _start(self, call: str, **args) -> dict:
        self._same_version()
        return self._link.call(call, timeout=LONG_S, job=secrets.token_hex(8), **args)

    def _same_version(self) -> None:
        other = differs(self._link.hello())
        if other:
            raise RuntimeError(_version_row(self.machine, other)["detail"])

    def found_job(self, log) -> RemoteJob | None:
        """The install of this app's still going on there, to follow; None without one."""
        if not self._good:
            return None
        try:
            now = self._link.call("status")
        except (NoAnswer, RuntimeError):
            return None
        if not (now.get("job") or {}).get("running"):
            return None
        return RemoteJob(now["job"]["kind"], self._link, log, lambda job: now)

    def spec(self, project: Project, label: str) -> dict:
        if not self._good or _saved(project) is None:
            return {"path": "", "text": None}
        try:
            return self._link.call("spec", project=project.id, stages=[project.stage_id(label)])
        except (NoAnswer, RuntimeError):  # no copy of it there yet
            return {"path": "", "text": None}

    def game_running(self) -> bool | None:
        """None when not known. Asked again and again: after no answer, not for a moment."""
        if not self._good or time.monotonic() < self._silent:
            return None
        try:
            return bool(self._link.call("game_running").get("running"))
        except (NoAnswer, RuntimeError):
            self._silent = time.monotonic() + SILENT_S
            return None


class RemoteJob(Job):
    """A job on the PC with the game, followed: its steps, its log and how it ends. The connection lost, it goes on there,
    and is found again. Cancel stops it there; while that PC does not answer, it stops following only."""

    thread_name = "acrmg-remote"
    patience: float | None = None  # seconds without an answer before it stops following; None: until stopped

    def __init__(self, kind: str, link: Link, log, begin: Callable[[RemoteJob], dict], sends: bool = False):
        super().__init__(log)
        self.kind = kind
        self._link = link
        self._begin = begin
        self._id = ""
        self._first = [{"stage": None, "step": "send files", "status": "running"}] if sends else []
        self._there: dict = {}  # its snapshot

    @property
    def goes_on(self) -> bool:
        """Whether it goes on without the app: the files are sent."""
        return bool(self._id)

    def sent(self, done: int, total: int) -> None:
        with self._lock:
            self.step = f"send files to {self._link.machine.name}: {done / 1e6:.0f}/{total / 1e6:.0f} MB"

    def _more(self) -> dict:
        s = self._there
        return {
            "kind": self.kind,
            "steps": [*(dict(x) for x in self._first), *(s.get("steps") or [])],
            "error": s.get("error"),
            "exit_code": s.get("exit_code"),
            "reasons": list(s.get("reasons") or []),
            "failed_stage": s.get("failed_stage"),
            "failed_step": s.get("failed_step"),
        }

    def _run(self) -> None:
        state, error = "failed", None
        try:
            if self._first:
                with self._lock:
                    self.step = f"send files to {self._link.machine.name}"
                self.log(self.step)
            now = self._begin(self)
            with self._lock:
                self._id = str(now.get("id") or "")
                for s in self._first:
                    s["status"] = "done"
            state = self._follow(now)
        except Cancelled:
            state = "cancelled"
            self.log("stopped")
        except Exception as e:  # noqa: BLE001 - shown in the app
            error = in_english(str(e)) or type(e).__name__
            self.log(f"FAILED: {error}")
        finally:
            with self._lock:
                if error is not None:
                    self._there = {**self._there, "error": error, "reasons": [error]}
                for s in self._first:
                    if s["status"] == "running":
                        s["status"] = state
                self.state, self.step = state, None
                self.finished = time.time()

    def _follow(self, now: dict) -> str:
        """Its log and its steps, until it ends: how it ended."""
        since, lost, told = 0, False, False
        silent = 0.0  # since when, once lost
        while True:
            if not self._id or now.get("id") != self._id:
                raise RuntimeError("remote mode was closed before the end: install again")
            for line in now["lines"]:
                self.log(str(line))
            since = now["next"]
            there = now["job"]
            with self._lock:
                self._there = there
                self.stage, self.step = there["stage"], there["step"]
            if not there["running"]:
                return there["state"]
            while True:
                stop = self._cancel.is_set()
                if not stop or told:
                    time.sleep(AGAIN_S if lost else POLL_S)
                try:
                    if stop and not told:
                        self._link.call("cancel")
                        told = True
                    now = self._link.call("status", timeout=CALL_S, since=since)
                except NoAnswer:
                    if stop:
                        self.log(f"{self._link.machine.name} does not answer: what it was doing goes on there")
                        raise Cancelled() from None
                    if lost and self.patience is not None and time.monotonic() - silent > self.patience:
                        raise RuntimeError(
                            f"{self._link.machine.name} no longer answers: what it was doing may go on there"
                        ) from None
                    if not lost:
                        self.log(
                            f"the connection to {self._link.machine.name} was lost: it goes on there, trying again"
                        )
                        lost, silent = True, time.monotonic()
                    continue
                if lost:
                    self.log(f"{self._link.machine.name} answers again")
                    lost = False
                break


def check_name(sid: str) -> None:
    if not files.is_stage_id(sid):
        raise RuntimeError(f"{sid}: name its folder with small letters, digits and _ only, for the other PC")


def _saved(project: Project | None) -> Path | None:
    """The project's folder; None without a project, or for a route file not saved as one."""
    if project is None:
        return None
    folder = stage_mod.project_dir(project.id)
    return folder if stage_mod.is_project(folder) else None


def _elsewhere(row: dict) -> dict:
    """A requirement of the PC with the game: what the app can do about it is done there."""
    out = {k: row.get(k) for k in ("key", "title", "detail", "command", "say", "again") if row.get(k)}
    return {
        "title": "",
        "detail": "",
        **out,
        "ok": bool(row.get("ok")),
        "there": bool(row.get("fix") or row.get("settings")),
    }


def _version_row(m: Machine, v: dict) -> dict:
    old = {"here": "this app", "there": f"the one on {m.name}"}.get(v["old"])
    detail = f"{v['here'] or '?'} here, {v['there'] or '?'} on {m.name}: " + (
        f"update {old}" if old else "install the same"
    )
    say = {"key": f"install.req.version.{v['old'] or 'other'}", "name": m.name, "here": v["here"], "there": v["there"]}
    return {
        "key": "version",
        "ok": False,
        "title": "The same version of the app on both PCs",
        "detail": detail,
        "say": say,
    }


def _failed_row(why: str) -> dict:
    return {"key": "remote_error", "ok": False, "title": "What the PC with the game answered", "detail": why}


def _files_row(why: str) -> dict:
    return {"key": "remote_files", "ok": False, "title": "The project's files on this PC", "detail": why, "again": True}


def _merge(row: dict, theirs: dict | None, answered: bool, ir_changed: bool) -> None:
    """A stage's row, as this PC knows the stage, with its state on the other."""
    if not answered:
        if row["state"] != "no_ir":
            row["state"] = "unknown"
        return
    got = theirs or {}
    if got.get("taken"):
        row["taken"] = got["taken"]
    if got.get("state") not in ("installed", "outdated"):
        return
    why = [w for w in got.get("why") or [] if w != IR_CHANGED]
    if ir_changed or IR_CHANGED in (got.get("why") or []):
        why.insert(0, IR_CHANGED)
    row.update(state="outdated" if why else "installed", installed_at=got.get("installed_at"))
    if why:
        row["why"] = why
