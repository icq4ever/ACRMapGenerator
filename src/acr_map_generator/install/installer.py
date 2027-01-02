"""Step 8 for a project, apart from the window that shows it: what is installed, and the jobs that install, take out and
check. Installer does it on this PC; remote/installer.py's RemoteInstaller has the same calls for a game on another PC,
where an Installer does the work."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import folders, game_textures, jobs, needs, play, stage_spec, status
from . import project as projects

Log = Callable[[str], None]


@dataclass(frozen=True)
class Project:
    """What step 8 takes of a project: its location (project.location) and its stages, each its label and its stage id.
    description: the menu's info box when the caller made it (a copy has only some of the project's Stage IRs)."""

    location: dict
    stages: list[tuple[str, str]]
    description: str | None = None

    @property
    def id(self) -> str:
        return self.location["id"]

    def stage_id(self, label: str) -> str:
        for name, sid in self.stages:
            if name == label:
                return sid
        raise KeyError(f"no stage {label!r} in the project")

    def acr_id(self, label: str) -> str:
        return stage_spec.acr_id(self.id, self.stage_id(label))

    def read(self) -> dict[str, stage_spec.Read]:
        """Each stage read once, for all that is asked of it."""
        return {sid: stage_spec.read_stage(sid) for _, sid in self.stages}

    def options(self, read: dict[str, stage_spec.Read]) -> dict:
        options = stage_spec.spec_options(self.location, [sid for _, sid in self.stages], read)
        if self.description is not None:
            options["description"] = self.description
        return options

    def to_install(self, labels: list[str], read: dict[str, stage_spec.Read]) -> list[tuple[str, Path, str]]:
        return projects.to_install(self.id, [(k, self.stage_id(k)) for k in labels], read)


class Installer:
    """Step 8 on this PC. Each *_job call returns the job, not started."""

    remote = False

    def states(self, project: Project | None) -> dict:
        """What the builder needs, the stages installed whose Stage IR is gone and, per stage of the project, whether it
        is installed (status.stage_states)."""
        out: dict = {"requirements": needs.requirements(), "lost": status.lost_stages()}
        if project is not None:
            read = project.read()
            options = project.options(read)
            out["stages"] = status.stage_states(project.stages, project.id, options, read)
            out["location"] = status.menu_location(project.location, options, out["stages"])
            out["edge_posts"] = options["edge_posts"]
        return out

    def install_job(self, project: Project, labels: list[str], log: Log, prepare: bool = False) -> jobs.InstallJob:
        read = project.read()
        return jobs.install_job(project.to_install(labels, read), project.options(read), log=log, prepare=prepare)

    def uninstall_job(self, project: Project, labels: list[str], log: Log) -> jobs.InstallJob:
        return jobs.uninstall_job([project.acr_id(k) for k in labels], log=log)

    def uninstall_lost_job(self, ids: list[str], log: Log) -> jobs.InstallJob:
        """All of them together: each one left stops the install."""
        lost = {s["id"] for s in status.lost_stages()}
        other = [i for i in ids if i not in lost]
        if other or not ids:
            raise RuntimeError(f"not a stage whose Stage IR is gone: {', '.join(other) or 'none given'}")
        return jobs.uninstall_job(ids, log=log)

    def check_job(self, log: Log) -> jobs.InstallJob:
        return jobs.check_job(log=log)

    def spec(self, project: Project, label: str) -> dict:
        """The stage's spec, <work>/acr/specs-ir/<id>.json: its path and text, text None until it is installed."""
        work = folders.work_dir()
        if work is None:
            return {"path": "", "text": None}
        f = folders.specs_dir(work) / f"{project.acr_id(label).lower()}.json"
        return {"path": str(f), "text": f.read_text(encoding="utf-8-sig") if f.is_file() else None}

    # Test play (play.py). The choice made last is kept by the window, where the stage is drawn.

    def play_offered(self, project: Project, label: str) -> dict:
        return play.offered(project.acr_id(label))

    def cars(self) -> list[dict]:
        """The game's cars as known now; read_cars asks the game."""
        return play.cars()

    def read_cars(self) -> list[dict]:
        return play.read_cars()

    def game_textures(self, wanted: list[str]) -> game_textures.Found:
        """Files of the game, for the 3D view or the command line, read from it when they are not kept."""
        return game_textures.read(wanted)

    def find_files(self, text: str) -> game_textures.Names:
        return game_textures.find(text)

    def play_job(self, project: Project, label: str, choice: dict, log: Log) -> jobs.InstallJob:
        return play.play_job(project.stage_id(label), project.acr_id(label), choice, log)

    def game_running(self) -> bool:
        return needs.game_running()
