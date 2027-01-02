"""Running the builder: the install, uninstall, check and fix jobs, each a list of steps (the builder's scripts)
run one after the other in the background."""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from .. import menu_pictures
from .. import native_terrain_texturing as ntt
from ..core.english import in_english
from ..core.files import console_text
from ..job import Cancelled, Job
from . import folders, kept, lock, moved, needs, prebuilt, stage_spec, status, tied, work_lock

# steps that go on when the app ends, the work folder locked until then: those that write in ~mods, and the one that
# starts the game, with Steam when it is closed
LET_FINISH = {"install", "uninstall", "mappings"}

# a job's steps: (stage or None for them all, the step's name, what it does: InstallJob)
Steps = Sequence[tuple[str | None, str, "list[str] | Callable"]]
ANSI = re.compile(chr(27) + r"\[[0-9;?]*[A-Za-z]")  # PowerShell's colours in its output (ESC [ ... m)
# PowerShell's error for a script stopped by `throw` (its ConciseView): "Exception: <script>:<line>", the line of code,
# a line of ~ under it, then the message on lines of "     | ...".
PS_ERROR = re.compile(r"^(?:[A-Za-z.]*Exception|Write-Error|[A-Za-z]*Error): ")
PS_LINE = re.compile(r"^\s*(?:Line|\d+)?\s*\|(?: (.*))?$")
# a step's exit codes that are an answer, not a failure (the job's exit_code has it): the check's "out of date", and Test
# play's when the game's files are not the ones the session was checked with (scripts/play-session.ps1)
OUT_OF_DATE, NOT_CHECKED = 3, (4, 5)
ANSWERS = {("check", "check"): (OUT_OF_DATE,), ("play", "prepare"): NOT_CHECKED}
# the steps that replace the files in ~mods: once started they are let finish, and so are the steps after them, which make
# the work folder agree with what is in the game
IN_GAME = ("install", "uninstall")


def failure_reasons(lines: list[str]) -> list[str]:
    """Why a builder step failed, from its output: the checks' FAIL lines (acr-ref stage-build and stage-check: "FAIL
    replay cameras: ..."), without "FAIL ", as the builder wrote them; without any, the message of the PowerShell
    error that stopped the script ("...acr-ref.exe failed (5)", "missing ..."). Empty when the output has neither."""
    fails = [ln.strip()[5:] for ln in lines if ln.strip().startswith("FAIL ")]
    if fails:
        return list(dict.fromkeys(fails))  # once each: stage-check may say one twice
    message: list[str] = []
    state = None  # None, "code" (the error's head and code), "message" (after the ~ line)
    for ln in lines:
        if PS_ERROR.match(ln.strip()):
            state, message = "code", []
            continue
        m = PS_LINE.match(ln) if state else None
        if m is None:
            state = None
            continue
        text = (m.group(1) or "").strip()
        if state == "code" and text.startswith("~"):
            state = "message"
        elif state == "message" and text:
            message.append(text)
    return [" ".join(message)] if message else []


def environment(game: Path, work: Path, usmap_file: Path | None) -> dict:
    env = {
        **os.environ,
        "ACR_GAME_DIR": str(game),
        "ACRXS_WORK": str(work),
        "ACRXS_PREFIX": folders.PREFIX,
        "ACRXS_CONTENT_ROOT": folders.CONTENT_ROOT,
    }
    if usmap_file:
        env["ACR_USMAP"] = str(usmap_file)
    if prebuilt.there():
        env[prebuilt.READY] = "1"
    return env


def pwsh(script: str, *args: str) -> list[str]:
    return [
        "pwsh",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(folders.BUILDER / script),
        *args,
    ]


def pwsh_call(script: str, *args: str, stages: list[Path] | None = None) -> list[str]:
    """The script run through -Command, for a list (-Stages a, b) that -File cannot pass: each value in single quotes."""

    def q(v: str) -> str:
        # PowerShell ends the text at a typographic single quote too
        return "'" + re.sub("(['\u2018-\u201b])", r"\1\1", str(v)) + "'"

    line = "& " + q(folders.BUILDER / script) + "".join(f" {a}" if a.startswith("-") else f" {q(a)}" for a in args)
    if stages is not None:
        line += " -Stages " + ", ".join(q(f) for f in stages)
    return ["pwsh", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", line]


DEV = " (dev)"  # after a project's location in the menu, while a pack's of the same name is in the game too


def name_locations(specs: list[Path], work: Path, log: Callable[[str], None]) -> None:
    """The locations' names in the specs about to be installed: a project's gets DEV when a pack's location has the same
    name, so its author tells the two apart, and loses it when none has. Only the menu's text: the logo and the plates
    keep the name (Location.PlateName). The containers do not have it, so nothing is built again."""

    def plain(loc: dict) -> str:
        return str(loc.get("PlateName") or loc.get("Name") or "")

    read = []
    for f in specs:
        try:
            spec = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(spec.get("Location"), dict):
            read.append((f, spec, status.origin(f.stem, work).get("kind") == "pack"))
    packs = {plain(spec["Location"]).casefold() for _, spec, pack in read if pack}
    for f, spec, pack in read:
        loc = spec["Location"]
        name = plain(loc)
        dev = bool(name) and not pack and name.casefold() in packs
        want = {**loc, "Name": name + DEV, "PlateName": name} if dev else dict(loc)
        if not dev and loc.get("PlateName"):
            want["Name"] = want.pop("PlateName")
        if want != loc:
            kept.renamed(f, {**spec, "Location": want}, work)
            log(f"  {f.name}: in the menu as {want['Name']}")


def lost_ir(work: Path, keep: set[str]) -> str | None:
    """Why the install step would fail, None when it would not: it builds the menu tables from every spec installed
    with its container, and one whose Stage IR is gone (lost_stages) and was not kept (kept.py) stops it. `keep`: the ACR ids (lowercase) whose
    spec is written again before then. Checked before the builds, which take minutes."""
    lost = [
        s
        for s in status.lost_stages(work, keep)
        if not kept.kept_ir(folders.specs_dir(work) / f"{s['id'].lower()}.json", work)
    ]
    if not lost:
        return None
    return (
        "the install also takes the stages already installed, and the Stage IR of "
        + "; ".join(f"{s['id']} (its Stage IR was in {s['ir']})" for s in lost)
        + " is gone: install it again from its project where it is now, or take it out of the game (8 · Install, "
        "Take out of the game)"
    )


def _decode(raw: bytes) -> str:
    """A line of the builder's output: UTF-8, else the console's code page; without colour codes, Windows'
    own errors in English."""
    return in_english(ANSI.sub("", console_text(raw)))


class InstallJob(Job):
    """Runs the builder's steps one after the other in a background thread: (stage, step name, command line or a
    Python callable; a callable that returns a command line has it run, made when the step starts). A failed step
    ends the job. With the package's finished tools (prebuilt.py) these are put into the work folder first. Cancel
    stops the step running, but not once the files in ~mods are being replaced (IN_GAME): from there on the job goes on
    to its end, and says how it ended."""

    thread_name = "acrmg-install"

    def __init__(
        self,
        kind: str,
        steps: list[tuple[str | None, str, list[str] | Callable[[], None]]],
        *,
        env: dict,
        cwd: Path,
        log: Callable[[str], None] | None = None,
    ):
        super().__init__(log)
        self.kind = kind  # install, uninstall, check, mappings, extract, play
        self.plan = steps
        self.env = env
        self.cwd = cwd
        self._proc: subprocess.Popen | None = None
        self._in_game = False  # a step of IN_GAME has started
        self._held: work_lock.WorkLock | None = None
        self.steps: list[dict] = [{"stage": s, "step": n, "status": "waiting"} for s, n, _ in steps]
        self.error: str | None = None
        self.exit_code: int | None = None  # the last command's
        self.reasons: list[str] = []  # why the failed step failed (failure_reasons), the builder's own words
        self.failed_stage: str | None = None  # the stage whose step failed; None: a step for them all (or none failed)
        self.failed_step: str | None = None
        self._output: list[str] = []  # the running command's lines, for failure_reasons

    def insert(self, at: int, step: tuple[str | None, str, list[str] | Callable]) -> None:
        """A step put in at this place, before the job starts."""
        self.plan.insert(at, step)
        self.steps.insert(at, {"stage": step[0], "step": step[1], "status": "waiting"})

    def cancel(self) -> None:
        super().cancel()
        with self._lock:
            proc, finish = self._proc, self._in_game
        if proc:
            self._stop(proc, finish)

    @staticmethod
    def _stop(proc: subprocess.Popen, finish: bool) -> None:
        if proc.poll() is None and not finish:  # pwsh, and the dotnet / retoc it started
            if needs._run(["taskkill", "/T", "/F", "/PID", str(proc.pid)]) is None:  # no taskkill (CI on Linux)
                proc.kill()

    def _more(self) -> dict:
        return {
            "kind": self.kind,
            "steps": [dict(s) for s in self.steps],
            "error": self.error,
            "exit_code": self.exit_code,
            "reasons": list(self.reasons),
            "failed_stage": self.failed_stage,
            "failed_step": self.failed_step,
        }

    def _command(self, args: list[str]) -> int:
        proc = (self._held.popen if self._held and self.step in LET_FINISH else subprocess.Popen)(
            args,
            cwd=self.cwd,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=needs.NO_WINDOW,
        )
        if self.step not in LET_FINISH:
            tied.tie(proc)
        with self._lock:
            self._proc, finish = proc, self._in_game
        if self._cancel.is_set():  # while it was started: cancel did not have it yet
            self._stop(proc, finish)
        self._output = []
        try:
            for raw in iter(proc.stdout.readline, b""):
                line = _decode(raw).rstrip()
                if line.strip():
                    self.log(f"  {line}")
                    self._output.append(line)
            return proc.wait()
        finally:
            proc.stdout.close()
            with self._lock:
                self._proc = None

    def _run(self) -> None:
        state = "done"
        held = contextlib.ExitStack()  # until the job is over
        try:
            if work := self.env.get("ACRXS_WORK"):
                held.enter_context(lock.held(Path(work)))
                self._held = held.enter_context(work_lock.WorkLock(Path(work)))
            if prebuilt.READY in self.env and prebuilt.there():
                prebuilt.place(Path(self.env["ACRXS_WORK"]), self.log)
            for i, (stage, name, what) in enumerate(self.plan):
                if self._cancel.is_set() and not self._in_game:
                    raise Cancelled()
                with self._lock:
                    self.stage, self.step = stage, name
                    self._in_game = self._in_game or name in IN_GAME
                    self.steps[i]["status"] = "running"
                self.log(f"{stage + ': ' if stage else ''}{name}")
                t0 = time.time()
                command = what() if callable(what) else what
                if command is None:
                    code = 0
                else:
                    code = self._command(command)
                    with self._lock:
                        self.exit_code = code
                if self._cancel.is_set() and code != 0 and not self._in_game:
                    raise Cancelled()
                ok = code == 0 or code in ANSWERS.get((self.kind, name), ())
                with self._lock:
                    self.steps[i]["status"] = "done" if ok else "failed"
                if not ok:
                    why = failure_reasons(self._output)
                    with self._lock:
                        self.reasons = why
                    raise RuntimeError(
                        f"{stage + ': ' if stage else ''}{name} failed (exit code {code})"
                        + (": " + "; ".join(why) if why else "")
                    )
                self.log(f"{stage + ': ' if stage else ''}{name} done in {time.time() - t0:.0f} s")
        except Cancelled:
            state = "cancelled"
            self.log("stopped")
            with self._lock:
                for s in self.steps:
                    if s["status"] == "running":
                        s["status"] = "cancelled"
        except Exception as e:  # noqa: BLE001 - shown in the app
            state = "failed"
            with self._lock:
                self.error = in_english(str(e))
                self.failed_stage, self.failed_step = self.stage, self.step
                if not self.reasons:  # a step of the app's own (keep spec, credits): its exception says why
                    self.reasons = [self.error]
                for s in self.steps:
                    if s["status"] == "running":
                        s["status"] = "failed"
            self.log(f"FAILED: {e}")
        finally:
            held.close()
            with self._lock:
                self.state, self.step = state, None
                self.finished = time.time()


def _setup() -> tuple[Path, Path, Path | None]:
    game, work = folders.game_dir(), folders.work_dir()
    if game is None:
        raise RuntimeError("Assetto Corsa Rally not found: choose its folder in Settings")
    problem = folders.work_problem(work, game)
    if problem:
        raise RuntimeError(problem)
    found, _ = needs.usmap(game, work)
    return game, work, found


def clash(stages: list[tuple[str, Path, str]], work: Path | None = None) -> str | None:
    """Why these stages (stage id, its Stage IR, its ACR id) cannot be installed as named, None when they can: a spec
    and a container are named by the ACR id in lowercase, so two stages whose ids differ only in case ("perafort_ss1":
    PerafortSS1, "perafort_ss_1": PerafortSs1) would take each other's place. Checked among these stages and against
    the specs there are, whose Stage IR is in another stage's folder (<project>/<stage>/stage_ir/<IR id>/) still
    there."""
    seen: dict[str, str] = {}
    for sid, ir, acr in stages:
        key = acr.lower()
        if key in seen:
            return f"{seen[key]} and {sid} get the same ACR id ({acr.lower()}): rename one of them"
        seen[key] = sid
        try:
            spec = json.loads((folders.specs_dir(work) / f"{key}.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        other = Path(spec.get("IrDir") or ".").resolve().parent.parent
        if other.is_dir() and other != Path(ir).resolve().parent.parent:
            return (
                f"{sid}: its ACR id ({acr.lower()}) is taken by the stage in {other}: rename one, or uninstall that one"
            )
    return None


def keep_spec(spec: Path, work: Path, log: Callable[[str], None]) -> Callable[[], None]:
    """The step after a stage's build: its spec (in pending_dir) goes to specs_dir, in place of the one before, and the
    content of the Stage IR it was built from (status.ir_record) becomes the installed one."""

    def keep() -> None:
        folders.specs_dir(work).mkdir(parents=True, exist_ok=True)
        os.replace(spec, folders.specs_dir(work) / spec.name)
        log(f"  {spec.name}: in {folders.specs_dir(work)}")
        record = folders.content_dir(work) / f"{spec.stem}.pending.json"
        if record.is_file():
            os.replace(record, folders.content_dir(work) / f"{spec.stem}.json")
        kept.done(spec.stem, work)

    return keep


def write_credits(sid: str, acr: str, work: Path) -> Callable[[], None]:
    """The stage's CREDITS.md written beside its container (folders.credits_file), from the project as it is now
    (who made it, the design's licence) and the data its build used: the install links it into ~mods."""

    def write() -> None:
        from ..core import credits
        from ..core.stage import load_stage

        files = folders.container(acr, Path()).name.replace(".utoc", ".*")
        credits.write(load_stage(sid), folders.credits_file(acr, folders.dist_dir(work)), files)

    return write


def _recorded(it: Item, spec: Path, work: Path, command: list[str]) -> Callable[[], list[str]]:
    """The build step: what it is built from recorded as it starts (_record), then the build's command line."""

    def start() -> list[str]:
        _record(it, spec, work)
        return command

    return start


OLD_NAMED = "stages installed before their names started with AcrMg: take them out first (asked when the app starts)"


def remove_ids(work: Path, ids: set[str], log: Callable[[str], None]) -> None:
    """These stages' files of the app's own (ACR ids, lowercase): their spec, the record of what they were built from
    and their container with its credits. Only zz_acrmg_s_<id>_P.* in dist: the install then takes them out of ~mods."""
    for a in sorted(ids):
        for f in [
            folders.specs_dir(work) / f"{a}.json",
            folders.content_dir(work) / f"{a}.json",
            folders.content_dir(work) / f"{a}.pending.json",
            *folders.dist_dir(work).glob(f"{folders.PREFIX}_s_{a}_P.*"),
        ]:
            if f.is_file():
                f.unlink()
                log(f"  removed {f}")
        kept.remove(a, work)


@dataclass
class Item:
    """A stage to install, wherever it comes from: a project (project_items) or a pack (packs/store.py). `args` gives
    gen-ir-spec.ps1's arguments, asked for when the step starts: the Stage IR may be put there by an earlier one."""

    name: str  # in the log and the steps: the stage id
    ir: Path
    acr: str
    args: Callable[[Path], list[str]]  # (the folder the spec is written to)
    credits: Callable[[], None]  # writes folders.credits_file
    origin: dict  # status.origin
    build: bool = True  # False: its container is there already, of this very Stage IR; only its spec is new


def project_items(stages: list[tuple[str, Path, str]], options: dict, work: Path) -> list[Item]:
    """The stages of a project (stage id, its Stage IR, its ACR id), with what the spec takes of their stage files."""
    items = []
    for sid, ir, acr in stages:
        st, error = stage_spec.read_stage(sid)  # once: what the spec takes of the stage file
        if st is None:
            raise RuntimeError(f"{sid}: {error or 'no stage file'}")
        args = spec_command_args(
            ir,
            acr,
            options,
            looks=stage_spec.road_look(st),
            native=ntt.stage_value(st),
            marshals=stage_spec.marshals(st),
            crowd=stage_spec.crowd(st),
            art=menu_pictures.for_stage(st),
        )
        items.append(Item(sid, ir, acr, args, write_credits(sid, acr, work), {"kind": "project", "stage": sid}))
    return items


def spec_command_args(
    ir: Path,
    acr: str,
    options: dict,
    *,
    looks,
    native: str | None,
    marshals: bool,
    art: tuple[Path | None, dict],
    crowd: str | None = None,
) -> Callable[[Path], list[str]]:
    def args(out_dir: Path) -> list[str]:
        sky = stage_spec.stage_sky(ir, options.get("country"))
        return stage_spec.spec_args(
            ir,
            acr,
            options,
            sky["utc_offset"] if sky else None,
            stage_spec.road_style(ir, looks),
            out_dir=out_dir,
            styles=stage_spec.road_styles(ir, looks),
            native=native,
            marshals=marshals,
            crowd=crowd,
            art=art,
        )

    return args


def _record(it: Item, spec: Path, work: Path) -> None:
    """The Stage IR's content recorded (status.ir_record) and what the menu tables take of it kept (kept.keep)."""
    status.ir_record(it.ir, it.acr, work, it.origin)
    kept.keep(spec, it.ir, kept.pending(it.acr, work))


def install_job(
    stages: list[tuple[str, Path, str]], options: dict, log: Callable[[str], None], prepare: bool = False
) -> InstallJob:
    """Install these stages of a project (stage id, its Stage IR, its ACR id): see install_items."""
    return install_items(stages, lambda work: project_items(stages, options, work), log, prepare=prepare)


def install_items(
    stages: list[tuple[str, Path, str]],
    items: Callable[[Path], list[Item]],
    log: Callable[[str], None],
    first: Steps = (),
    last: Steps = (),
    prepare: bool = False,
) -> InstallJob:
    """Spec and container of each stage (stage id, its Stage IR, its ACR id; items(work): the same ones, with what their
    specs take), then the install of every spec there is. The spec is written to pending_dir and goes to specs_dir once
    its container is built (keep_spec). first, last: the caller's own steps before and after. Raises when something it
    needs is missing, and while stages built before the AcrMg prefix are there (status.old_named): the install would put
    them in the game again. prepare: the mappings and the host level are made first when they are missing or of another
    game version (needs.to_prepare)."""
    reqs = needs.requirements()
    fixes = needs.to_prepare(reqs) if prepare else []
    missing = needs.ready(_but_fixed(reqs, fixes))
    if missing:
        raise RuntimeError(missing)
    game, work, found = _setup()
    old = status.old_named(work)
    if old:
        raise RuntimeError(f"{OLD_NAMED}: {', '.join(old)}")
    taken = clash(stages, work)
    if taken:
        raise RuntimeError(taken)
    gone = lost_ir(work, {acr.lower() for _, _, acr in stages})
    if gone:
        raise RuntimeError(gone)
    unknown = moved.unknown(work, game, {acr.lower() for _, _, acr in stages})
    if unknown:
        raise RuntimeError(unknown)
    with work_lock.WorkLock(work):
        kept.keep_missing(work, {acr.lower() for _, _, acr in stages}, log)
    env = environment(game, work, found)
    steps: list = [*(s for what in fixes for s in _fix_steps(what, game, work, env)), *first]
    pending = folders.pending_dir(work)
    for i, it in enumerate(items(work)):
        spec = pending / f"{it.acr.lower()}.json"
        steps.append((it.name, "spec", lambda it=it: pwsh("scripts/gen-ir-spec.ps1", *it.args(pending))))
        if not it.build:
            steps.append((it.name, "record", functools.partial(_record, it, spec, work)))
            steps.append((it.name, "keep spec", keep_spec(spec, work, log)))
            steps.append((it.name, "credits", it.credits))
            continue
        build = ["-Stages", str(spec), "-Prefix", folders.PREFIX, "-SkipRegistry"]
        if i:
            build.append("-SkipToolBuild")  # acr-ref and acr-additive: built by the first stage's
        command = pwsh("mods/additive/build.ps1", *build)
        steps.append((it.name, "build", _recorded(it, spec, work, command)))
        steps.append((it.name, "keep spec", keep_spec(spec, work, log)))
        steps.append((it.name, "credits", it.credits))

    def install_all() -> list[str]:  # when the builds are done: a stage installed for the first time has its spec now
        specs = status.installed_with(work, log)
        name_locations(specs, work, log)
        specs = kept.menu_specs(work, specs)
        return pwsh_call("scripts/install-ir-stages.ps1", "-Prefix", folders.PREFIX, stages=specs)

    steps.append((None, "install", install_all))
    steps += last
    return InstallJob("install", steps, env=env, cwd=folders.BUILDER, log=log)


def uninstall_job(acr_ids: list[str], log: Callable[[str], None], last: Steps = ()) -> InstallJob:
    """Take these stages out: the other stages are installed again (none left: the registry goes too), then these
    stages' specs and containers go. In that order, so a failed install leaves them listed, to take out again. last: the caller's own steps after."""
    if needs.game_running():
        raise RuntimeError("Assetto Corsa Rally is running: close it first")
    game, work, found = _setup()
    drop = {a.lower() for a in acr_ids}
    gone = lost_ir(work, drop)
    if gone:
        raise RuntimeError(gone)
    unknown = moved.unknown(work, game, drop)
    if unknown:
        raise RuntimeError(unknown)

    def remove() -> None:
        remove_ids(work, drop, log)

    with work_lock.WorkLock(work):
        kept.keep_missing(work, drop, log)
    rest = [f for f in status.installed_with(work, log) if f.stem.lower() not in drop]

    def install_rest() -> list[str]:  # once the job has the work folder: a running install reads these files
        name_locations(rest, work, log)
        return pwsh_call("scripts/install-ir-stages.ps1", "-Prefix", folders.PREFIX, stages=kept.menu_specs(work, rest))

    steps = [
        (
            None,
            "install" if rest else "uninstall",
            install_rest if rest else pwsh("scripts/install-ir-stages.ps1", "-Prefix", folders.PREFIX, "-Uninstall"),
        ),
        (None, "remove", remove),
        *last,
    ]
    return InstallJob("uninstall", steps, env=environment(game, work, found), cwd=folders.BUILDER, log=log)


def check_job(log: Callable[[str], None]) -> InstallJob:
    """install-ir-stages.ps1 -Check: whether the other stage mods the install stacked on changed since (exit code 3)."""
    if not status.read_state().get("ids"):
        raise RuntimeError("nothing installed from the app yet: nothing to check")
    game, work, found = _setup()
    steps = [(None, "check", pwsh("scripts/install-ir-stages.ps1", "-Prefix", folders.PREFIX, "-Check"))]
    return InstallJob("check", steps, env=environment(game, work, found), cwd=folders.BUILDER, log=log)


def fix_job(what: str, log: Callable[[str], None]) -> InstallJob:
    """A missing piece the app can make: "mappings" or "extract" (_fix_steps). Refused while a row it needs first is
    missing (needs.FIX_AFTER)."""
    game, work, found = _setup()
    first = needs.blocked(needs.requirements(), what)
    if first is not None:
        raise RuntimeError(f"{first['title']} is needed first: {first['detail']}")
    env = environment(game, work, found)
    return InstallJob(what, _fix_steps(what, game, work, env), env=env, cwd=folders.BUILDER, log=log)


def prepare_job(fixes: list[str], log: Callable[[str], None]) -> InstallJob:
    """These fixes (needs.to_prepare) one after the other, with no window to ask for them (remote mode)."""
    game, work, found = _setup()
    missing = needs.ready(_but_fixed(needs.requirements(), fixes))
    if missing:
        raise RuntimeError(missing)
    env = environment(game, work, found)
    steps = [s for what in fixes for s in _fix_steps(what, game, work, env)]
    return InstallJob("prepare", steps, env=env, cwd=folders.BUILDER, log=log)


def _but_fixed(reqs: list[dict], fixes: list[str]) -> list[dict]:
    return [r for r in reqs if needs.FIXED_BY.get(r["key"]) not in fixes]


def _use_mappings(game: Path, work: Path, env: dict) -> None:
    """The mappings there are now, for the job's steps to come: they may have been read since it was made."""
    found, _ = needs.usmap(game, work)
    if found:
        env["ACR_USMAP"] = str(found)


def _fix_steps(what: str, game: Path, work: Path, env: dict) -> list:
    """The steps of "mappings" (acr-mappings dump: starts the game, reads its types, closes it; then validate, which
    reads the game's own files with them) or "extract" (mods/stage/build.ps1 -ExtractOnly: the host level and texture
    templates from the game's paks). env: the job's, which gets the mappings once they are read."""
    if what == "mappings":
        tool = prebuilt.mappings_tool(work)
        if needs.game_running():
            raise RuntimeError("Assetto Corsa Rally is running: close it first (reading the mappings starts it)")
        finished = prebuilt.there()
        if not finished and needs.dotnet_sdk() is None:
            raise RuntimeError("the .NET SDK 10 was not found: install it first (the mappings are checked with it)")
        where = ["--game", str(game), "--cache-dir", str(work / "mappings")]
        tool_dir = work / "bin" / "acr-additive"  # where mods/additive/build.ps1 builds it too
        project = folders.BUILDER / "tools" / "acr-additive" / "AcrAdditive.csproj"
        build = [
            # first, so that the game is not started for nothing when it does not build
            (
                None,
                "check tool",
                ["dotnet", "publish", str(project), "-c", "Release", "-o", str(tool_dir), "--nologo", "-v", "q"],
            ),
        ]

        def validate() -> list[str]:
            _use_mappings(game, work, env)  # the steps after this one too, with an extraction or not
            return [str(tool), "validate", *where, "--tool", str(tool_dir / "acr-additive.exe")]

        return [
            *([] if finished else build),
            # any game build: the one acr-mappings was verified on is older than the game soon after each update, and
            # validate tells whether the mappings are good. --force: those that failed it are not taken from the cache.
            (None, "mappings", [str(tool), "dump", *where, "--allow-build-mismatch", "--force"]),
            (None, "validate", validate),
        ]
    if what == "extract":

        def extract() -> list[str]:
            _use_mappings(game, work, env)
            # without its stamp the script extracts all of it again; with it, only the files that are not there
            (work / needs.LEGACY_STAMP).unlink(missing_ok=True)
            return pwsh("mods/stage/build.ps1", "-ExtractOnly")

        return [(None, "extract", extract)]
    raise ValueError(f"nothing to do for {what!r}")
