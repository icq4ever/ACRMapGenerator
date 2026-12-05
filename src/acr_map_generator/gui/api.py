"""What the GUI page calls (window.pywebview.api.<name> in web/app.js). Every call returns plain data; errors
come back as {"error": message} so the page can show them."""

from __future__ import annotations

import os
import traceback
from pathlib import Path

from ..core.stage import stage_exists, stage_path
from ..core.surfaces import SURFACES
from ..session import Session

PROJECT_FILES = ("ACR Map Generator projects (*.acrmg)",)
ROUTE_FILES = ("Route files (*.kml;*.kmz;*.gpx;*.geojson)",)  # imported as a new project
OPENS = {".acrmg", ".kml", ".kmz", ".gpx", ".geojson"}  # a project, or a route file (the app started with one)

# the map's surface colours, close to what the surface looks like (the lines get a casing that contrasts with
# them, so pale ones such as snow still read on a pale map)
GUI_COLORS = {
    "TarmacSmooth": "#45484d",  # dark grey
    "Concrete": "#b4b7bb",  # light grey
    "Cobblestones": "#7d7266",  # grey-brown stone
    "GravelFine": "#6b4423",  # dark brown
    "GravelHard": "#c2955a",  # light brown
    "Rock": "#8a8a8a",
    "Sand": "#e2c48a",
    "Grass": "#5f9e3a",
    "GrassGreece": "#8aa04a",
    "GrassWales": "#4f8f3a",
    "GrassFinland": "#5d8f4f",
    "SnowSweden": "#eef2f6",  # very light grey
    "DeepSnowSweden": "#d3dde7",
    "SnowBankSweden": "#c3d0dc",
    "DeepSnowLivigno": "#d3dde7",
    "IceLivigno": "#a9d9f2",  # pale blue
}
GUI_CATEGORY_COLORS = {"Tarmac": "#45484d", "Gravel": "#a0703a", "Snow": "#e6ecf2"}


def gui_color(name: str) -> str:
    if name in GUI_COLORS:
        return GUI_COLORS[name]
    s = SURFACES.get(name)
    return GUI_CATEGORY_COLORS.get(s.category, "#2e7dff") if s else "#2e7dff"


def _safe(fn):
    def call(self, *args):
        try:
            return fn(self, *args)
        except Exception as e:  # shown in the page; the traceback goes to the console
            traceback.print_exc()
            msg = e.args[0] if isinstance(e, KeyError) and e.args else str(e)
            return {"error": msg or type(e).__name__}

    call.__name__ = fn.__name__
    call.__doc__ = fn.__doc__
    return call


def _app_info() -> dict:
    """Name, version, summary, author (no email), repository and licence, from the package's metadata."""
    from importlib import metadata

    try:
        md = metadata.metadata("acr-map-generator")
        version = metadata.version("acr-map-generator")
    except metadata.PackageNotFoundError:  # running from a source tree that is not installed
        return {"name": "ACR Map Generator", "version": "", "repository": REPOSITORY}
    urls = dict(u.split(", ", 1) for u in md.get_all("Project-URL") or [] if ", " in u)
    author = md.get("Author") or (md.get("Author-email") or "").split("<")[0].strip()
    return {
        "name": "ACR Map Generator",
        "version": version,
        "summary": md.get("Summary", ""),
        "author": author,
        "repository": urls.get("Repository", REPOSITORY),
        "license": md.get("License-Expression") or md.get("License", ""),
    }


REPOSITORY = "https://github.com/icq4ever/ACRMapGenerator"


class Api:
    def __init__(self, initial_file: str | None = None):
        self._window = None  # set by app.py; underscore: not exposed to the page
        self._session: Session | None = None
        self._initial = initial_file
        self._job = None  # the running or last BuildJob
        self._files = None  # FileServer for the 3D view, started when first needed

    def _opts(self, opts: dict | None) -> dict:
        opts = opts or {}
        return {"gravel": opts.get("gravel") or "GravelHard"}

    @_safe
    def info(self) -> dict:
        return {
            "surfaces": [
                {"name": s.name, "category": s.category, "color": gui_color(s.name)} for s in SURFACES.values()
            ],
            "gravels": [n for n in SURFACES if n.startswith("Gravel")],
            "initial_file": self._initial,
            "app": _app_info(),
            "debug": os.environ.get("ACRMG_GUI_DEBUG") == "1",
        }

    def open_url(self, url: str) -> None:
        """A web link in the system browser (not in the app's window); http(s) only."""
        import webbrowser

        if str(url).startswith(("https://", "http://")):
            webbrowser.open(url)

    @_safe
    def choose_file(self) -> dict | None:
        import webview

        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=PROJECT_FILES)
        return self.open_file(paths[0]) if paths else None

    @_safe
    def choose_import(self) -> dict | None:
        """A route file chosen to import as a new project: its name, the project id and country it would get, and
        whether that project is there already (the page then asks for the name)."""
        import webview

        from ..core.stage import project_dirs
        from ..process.route_import import plan_file

        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=ROUTE_FILES)
        if not paths:
            return None
        plan = plan_file(paths[0])
        loc = plan.location
        return {
            "path": str(paths[0]),
            "file": Path(paths[0]).name,
            "name": loc.get("name") or Path(paths[0]).stem,
            "country": loc.get("country") or "",
            "stages": len(plan.stages),
            "exists": any(p.name == loc["id"] for p in project_dirs()),
        }

    @_safe
    def import_route(self, path: str, name: str, country: str) -> dict:
        """A route file imported as a new project named `name`: the project made, its stages written into it as
        their route files (<stage>/<stage>.route.geojson), then opened. The file itself is left as it is."""
        from ..core.stage import new_project

        folder = new_project(name, country)
        try:
            s = Session(path)
            s.edit_location(name=name.strip())  # the KML document's name is the location: the project's
            saved = s.save()
        except Exception:
            from ..core.migrate import _remove

            _remove(folder)  # no half-made project
            raise
        return self.open_file(str(saved))

    @_safe
    def open_file(self, path: str) -> dict:
        """Open a project (its folder or its .acrmg file), or a route file. A route file whose location is a project opens
        that project instead: the edits saved before are there (the file given is only read). A project outside the
        projects folder is remembered."""
        from ..core import paths
        from ..core import stage as stage_mod

        p = Path(path)
        if not p.is_dir() and (p.suffix.lower() not in OPENS or p.name.startswith(".")):
            return {
                "error": f"{p.name} is not a project (.acrmg) or a route file: Open takes a project, Import a route file"
            }
        if p.is_dir() or p.suffix.lower() == stage_mod.PROJECT_SUFFIX:
            folder = p if p.is_dir() else p.parent
            if not stage_mod.is_project(folder):
                return {"error": f"{folder} is not an ACR Map Generator project (no {folder.name}.acrmg in it)"}
            p = stage_mod.project_route_file(folder)
        if stage_mod.is_project(p.parent) and p.parent.parent.resolve() != stage_mod.PROJECTS_DIR.resolve():
            paths.remember_project(p.parent)
        path = str(p)
        s = Session(path)
        saved = s.save_path
        instead = None
        if saved.is_file() and saved.resolve() != Path(path).resolve():
            s, instead = Session(saved), Path(path).name
        self._session = s
        info = self._file_info()
        if instead:
            info["opened_instead_of"] = instead
        return info

    @_safe
    def new_project(self, name: str, country: str) -> dict:
        """A new, empty project in the projects folder, opened: stages are then drawn with New stage."""
        from ..core.stage import new_project

        return self.open_file(str(new_project(name, country)))

    def settings(self) -> dict:
        from ..core import paths
        from ..core import stage as stage_mod

        return {"projects_dir": str(stage_mod.PROJECTS_DIR), "default_projects_dir": str(paths.default_projects_dir())}

    @_safe
    def choose_projects_dir(self) -> dict | None:
        """A new projects folder chosen by the user: see set_projects_dir."""
        import webview

        from ..core import stage as stage_mod

        chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(stage_mod.PROJECTS_DIR))
        if not chosen:
            return None
        return self.set_projects_dir(chosen if isinstance(chosen, str) else chosen[0])

    @_safe
    def set_projects_dir(self, folder: str | None, mode: str | None = None) -> dict:
        """Change the projects folder (None: the default). The projects in the old folder go with it, whole: mode
        "move" or "copy" (a copy's originals are then not listed). Without a mode, when there are any, nothing changes
        and {"ask": {...}} says what would go (the page asks). When a move or copy fails, nothing changes."""
        from ..core import paths, relocate
        from ..core import stage as stage_mod

        new = Path(folder).resolve() if folder else paths.default_projects_dir()
        old_dir = stage_mod.PROJECTS_DIR
        if new == old_dir.resolve():
            return self.settings()
        inside = [p for p in stage_mod.project_dirs() if p.parent.resolve() == old_dir.resolve()]
        if inside and mode is None:
            return {
                **self.settings(),
                "ask": {
                    "folder": str(new),
                    "projects": [p.name for p in inside],
                    "bytes": sum(relocate.size_of(p) for p in inside),
                    "same_drive": relocate.same_drive(old_dir, new),
                },
            }
        if inside and self._job and self._job.running:
            return {"error": "A build is running: change the projects folder once it is done"}
        open_project = stage_mod.project_dir(self._session.location["id"]) if self._session else None
        moved = relocate.transfer(inside, new, mode, log=print) if inside else relocate.Transfer()
        s = paths.load_settings()
        if new != paths.default_projects_dir().resolve():
            s["projects_dir"] = str(new)
        else:
            s.pop("projects_dir", None)
        paths.save_settings(s)
        stage_mod.PROJECTS_DIR = paths.projects_dir()  # the default one is made with the first project
        if "projects_dir" in s:
            stage_mod.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
        for p in inside:  # left in the old folder (a name taken in the new one): still listed
            if p.exists() and mode == "move":
                paths.remember_project(p)
        info = self.settings()
        info["moved"] = [p.name for _, p in moved.done]
        info["notes"] = moved.skipped
        if paths.onedrive_root(stage_mod.PROJECTS_DIR):
            info["warning"] = (
                "This folder is in OneDrive: the builds are many large files, syncing them is slow and can lock files "
                "mid-build."
            )
        for old, now in moved.done:  # the project open went too: open it where it is now
            if open_project and old.resolve() == open_project.resolve():
                info["file"] = self.open_file(str(stage_mod.project_route_file(now)))
        return info

    def _unsaved_notes(self) -> list[str]:
        """The open project's stages with pacenote edits not saved yet (a draft)."""
        from ..core.stage import pacenotes_draft_path

        return [
            st.stage_id
            for st in self._session.stages
            if stage_exists(st.stage_id) and pacenotes_draft_path(st.stage_id).exists()
        ]

    def _file_info(self) -> dict:
        from ..core import stage as stage_mod

        s = self._session
        project = stage_mod.project_dir(s.location["id"])
        return {
            "warnings": stage_mod.project_warnings(project) if stage_mod.is_project(project) else [],
            "project": str(project) if stage_mod.is_project(project) else None,
            "file": str(s.trace_file),
            "name": s.trace_file.name,
            "saved": s.trace_file.resolve() == s.save_path.resolve(),  # the project itself, not a route file
            "pacenotes_unsaved": self._unsaved_notes(),
            "location": s.location,
            "location_edited": s.location_edited,
            "description": s.location_description,
            "author": s.author,
            "stages": [
                {
                    "label": st.label,
                    "stage_id": st.stage_id,
                    "marks": st.marks,
                    "exists": stage_exists(st.stage_id),
                }
                for st in s.stages
            ],
        }

    @_safe
    def outline(self, key: str) -> dict:
        return self._session.outline(key)

    @_safe
    def outlines(self) -> dict:
        """Every stage as drawn (line and placemarks): the file tree and the overview map, with no download."""
        return {"stages": [self._session.outline(st.label) for st in self._session.stages]}

    @_safe
    def set_marks(self, key: str, marks: list) -> dict:
        """The stage's placemarks as edited on the map: [{name, lon, lat}]."""
        self._session.set_marks(key, marks)
        return {"edited": self._session.edited}

    @_safe
    def set_line(self, key: str, coords: list) -> dict:
        """The stage's line as edited on the map: [[lon, lat], ...]."""
        self._session.set_line(key, coords)
        return {"edited": self._session.edited}

    @_safe
    def set_side_roads(self, key: str, roads: list) -> dict:
        """The stage's side roads as edited on the map: [{name, coords: [[lon, lat], ...]}], junction to tape."""
        self._session.set_side_roads(key, roads)
        return {"edited": self._session.edited}

    @_safe
    def restore_side_roads(self, key: str, roads: list, zones: list) -> dict:
        """The stage's side roads and zones put back as they were (undo)."""
        self._session.restore_side_roads(key, roads, zones)
        return {"edited": self._session.edited}

    @_safe
    def refill_side_roads(self, key: str) -> dict:
        """The stage's side roads replaced by OSM's (zones kept)."""
        n = self._session.refill_side_roads(key)
        return {"count": n, "edited": self._session.edited}

    @_safe
    def add_missing_side_roads(self, key: str) -> dict:
        """Add the side roads OSM has that the stage's list lacks; the others stay as they are."""
        n = self._session.add_missing_side_roads(key)
        return {"added": n, "edited": self._session.edited}

    @_safe
    def set_side_zones(self, key: str, zones: list) -> dict:
        """The stage's side-road zones: [{length_m, coords: [[lon, lat], ...]}]; its side roads follow."""
        self._session.set_side_zones(key, zones)
        return {"edited": self._session.edited}

    @_safe
    def set_side_road_length(self, key: str, index: int, length_m: float) -> dict:
        """One side road traced again to length_m (along OSM; a hand-drawn one is only cut)."""
        self._session.set_side_road_length(key, index, length_m)
        return {"edited": self._session.edited}

    @_safe
    def set_color(self, key: str, color: str) -> dict:
        """A stage's line colour ("#rrggbb"), written into the KML when saved."""
        self._session.set_color(key, color)
        return {"edited": self._session.edited}

    @_safe
    def set_place(self, key: str, place: str) -> dict:
        """A stage's place, its menu name (saved as its KML folder's description)."""
        self._session.set_place(key, place)
        return {"edited": self._session.edited}

    @_safe
    def rename(self, key: str, name: str) -> dict:
        """A stage's new name (saved into the KML), e.g. "SS3 Maurines"."""
        self._session.rename(key, name)
        return {"edited": self._session.edited}

    # --- drawing a new stage ---

    @_safe
    def draw_snap(self, lonlat: list) -> dict:
        """The first point of a new line, on the nearest road when there is one."""
        return self._session.drawer().snap(lonlat)

    @_safe
    def draw_leg(self, a: list, b: list, follow_roads: bool = True) -> dict:
        """The way from a to b ([lon, lat]) along the roads, or straight."""
        return self._session.drawer().leg(a, b, follow_roads)

    @_safe
    def add_stage(self, name: str, coords: list, place: str = "") -> dict:
        label = self._session.add_stage(name, coords, place)
        return {"label": label, "file": self._file_info()}

    @_safe
    def remove_stage(self, key: str) -> dict:
        self._session.remove_stage(key)
        return {"file": self._file_info()}

    @_safe
    def delete_stage(self, key: str) -> dict:
        """Delete a stage: a new one at once, one in the project on Save (keep_stage takes it back until then)."""
        self._session.delete_stage(key)
        return {"file": self._file_info()}

    @_safe
    def keep_stage(self, key: str) -> dict:
        self._session.keep_stage(key)
        return {"file": self._file_info()}

    @_safe
    def edit_location(self, name: str | None = None, description: str | None = None) -> dict:
        """The location's name and description (saved as the KML document's); the stage ids follow the name."""
        self._session.edit_location(name, description)
        return {"file": self._file_info()}

    @_safe
    def edit_author(self, name: str = "", email: str = "", url: str = "") -> dict:
        """The route file's author (email and url optional), saved into the KML and the stage files."""
        self._session.edit_author(name, email, url)
        return {"file": self._file_info()}

    @_safe
    def revert(self, key: str) -> dict:
        self._session.revert(key)
        return {"edited": self._session.edited}

    @_safe
    def save(self, overwrite: bool = False, move: bool = False) -> dict:
        """The edits into the project, <location>/<location>.acrmg and its stages' route files (a route file
        opened is only read; once saved, the app works on the project), and the pacenote edits not saved yet
        (Pacenotes: over the named version in use, builds.save_pacenote_drafts). A renamed location or stage moves first:
        its folder or files, stage ids, data, results and Stage IR ids; without `move`, that is reported (confirm_move)
        and nothing changes.
        overwrite: replace a file saved there from before; without it, such a file is reported (confirm_overwrite)."""
        s = self._session
        plan = s.planned_moves()  # a renamed location or stage: its files, data and results move first
        if plan:
            if self._job and self._job.running:
                return {"error": "A build is running: save when it is done (a rename moves files and data)."}
            if not move:
                return {"confirm_move": plan}
            s.apply_moves()
        from ..builds import save_pacenote_drafts
        from ..core.route_store import stage_folders

        out = s.save_path
        first = out.resolve() != s.trace_file.resolve()
        if stage_folders(out.parent) and first and not overwrite:
            return {"confirm_overwrite": str(out)}  # a route file opened from elsewhere, onto a project's stages
        path = None
        if first or s.edited or s.location_edited:
            path = str(s.save())
        notes = save_pacenote_drafts([st.stage_id for st in s.stages])
        return {
            "path": path,
            "from": str(s.trace_file) if first else None,
            "pacenotes": notes,
            "file": self._file_info(),
        }

    @_safe
    def export_kml(self) -> dict | None:
        """The location's stages, all of them, as one KML where the user chooses (their lines, placemarks and side
        roads as they are now): to share, or to import again. The project stays as it is."""
        import webview

        s = self._session
        if not s.stages:
            return {"error": "No stage yet: draw one first."}
        chosen = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(Path.home()),
            save_filename=f"{s.location['id']}.kml",
            file_types=("KML (*.kml)",),
        )
        if not chosen:
            return None
        path = chosen if isinstance(chosen, str) else chosen[0]
        if not path.lower().endswith(".kml"):
            path += ".kml"
        out = s.export_kml(path)
        return {"path": str(out), "stages": len(s.stages)}

    @_safe
    def preview(self, key: str, opts: dict | None = None) -> dict:
        return self._session.preview(key, **self._opts(opts))

    @_safe
    def stage_text(self, key: str, opts: dict | None = None) -> dict:
        return {"text": self._session.stage_text(key, **self._opts(opts))}

    @_safe
    def write(self, key: str, opts: dict | None = None) -> dict:
        res = self._session.write(key, **self._opts(opts))
        return {"path": str(Path(res.stage_path).resolve()), "created": res.created}

    # --- Build ---

    def _stage_by_id(self, stage_id: str):
        for st in self._session.stages:
            if st.stage_id == stage_id:
                return st
        raise KeyError(f"no stage {stage_id!r} in the open file")

    def _route_changed(self, label: str, opts: dict | None = None) -> bool | None:
        """The route or placemarks were edited since the stage file was written (None: cannot tell, e.g. the route
        has errors). [source] (the route file's name, the import date, the author) and comment lines are left out of
        the comparison: the build uses neither, and the file's name changes when the app saves into the project."""
        st = self._session.stage(label)
        path = stage_path(st.stage_id)
        if path is None:
            return None
        try:
            now = self._session.stage_text(label, **self._opts(opts))
        except Exception:  # noqa: BLE001 - an analysis error shows in Route
            return None

        from ..process.route_import import replace_blocks

        def norm(text: str) -> str:
            kept = replace_blocks(text, {"source": ""}).splitlines()
            return "\n".join(ln for ln in kept if ln.strip() and not ln.lstrip().startswith("#"))

        return norm(now) != norm(path.read_text(encoding="utf-8"))

    @_safe
    def build_states(self, opts: dict | None = None) -> dict:
        """Per stage of the open file: its stage file and how far it is built (none / stale / built)."""
        from .. import pipeline

        out = {}
        for st in self._session.stages:
            row = {"stage_id": st.stage_id, "file": stage_exists(st.stage_id)}
            if row["file"]:
                try:
                    steps = {r["step"]: r["state"] for r in pipeline.status(st.stage_id)}
                    built = [v for v in steps.values() if v != "n/a"]
                    row["state"] = (
                        "built"
                        if all(v == "ok" for v in built)
                        else "none"
                        if all(v == "missing" for v in built)
                        else "stale"
                    )
                    row["centreline"] = steps.get("centreline")
                    row["stage_ir"] = steps.get("stage_ir")  # the 3D view's terrain (Pacenotes builds it when missing)
                    row["todo"] = [k for k, v in steps.items() if v not in ("ok", "n/a")]  # what a build would run
                except Exception as e:  # noqa: BLE001 - a stage file that does not load
                    row["state"], row["error"] = "error", str(e)
            else:
                row["state"] = "none"
            row["route_changed"] = self._route_changed(st.label, opts)
            out[st.label] = row
        return {"stages": out, "job": self._job.snapshot() if self._job else None}

    @_safe
    def build(self, keys: list, opts: dict | None = None, force: bool = False, targets: list | None = None) -> dict:
        """Write each stage's file from the route, then build it (in the background; see build_status): every step, or
        what `targets` need (Pacenotes' 3D: ["stage_ir"])."""
        from ..builds import BuildJob

        if self._job and self._job.running:
            raise RuntimeError("a build is running")
        s = self._session
        by_id = {s.stage(k).stage_id: s.stage(k).label for k in keys}
        o = self._opts(opts)

        def prepare(stage_id: str) -> None:
            res = s.write(by_id[stage_id], **o)
            s.log.append(f"{stage_id}: stage file {'created' if res.created else 'updated'}")

        self._job = BuildJob(
            list(by_id),
            force=bool(force),
            prepare=prepare,
            log=s.log.append,
            targets=list(targets) if targets else None,
        ).start()
        return self._job.snapshot()

    @_safe
    def fetch(self, keys: list, opts: dict | None = None) -> dict:
        """Write each stage's file from the route, then fetch its data around its line (in the background, as a build;
        see build_status): the build's download steps only (pipeline.FETCH_STEPS)."""
        from .. import pipeline
        from ..builds import BuildJob

        if self._job and self._job.running:
            raise RuntimeError("a build or a fetch is running")
        s = self._session
        by_id = {s.stage(k).stage_id: s.stage(k).label for k in keys}
        o = self._opts(opts)

        def prepare(stage_id: str) -> None:
            res = s.write(by_id[stage_id], **o)
            s.log.append(f"{stage_id}: stage file {'created' if res.created else 'updated'}")

        self._job = BuildJob(list(by_id), prepare=prepare, log=s.log.append, targets=list(pipeline.FETCH_STEPS)).start()
        return self._job.snapshot()

    @_safe
    def fetch_states(self) -> dict:
        """Per stage of the open file, what its data covers for its line as it is now (saved or not): none, update or
        current, and the stretches of the line not covered (builds.fetch_view)."""
        from ..builds import fetch_view

        out = {}
        for st in self._session.stages:
            line = [tuple(c) for c in self._session.outline(st.label)["trace"]]
            try:
                out[st.label] = fetch_view(st.stage_id, line)
            except Exception as e:  # noqa: BLE001 - a stage file that does not load: fetching writes it again
                out[st.label] = {"state": "update", "missing": [], "todo": [], "error": str(e)}
        return {"stages": out, "job": self._job.snapshot() if self._job else None}

    def build_status(self) -> dict | None:
        """The build's progress: stage, step, download progress [n, total], per-step results."""
        return self._job.snapshot() if self._job else None

    def build_cancel(self) -> None:
        """Stop the build before its next step."""
        if self._job:
            self._job.cancel()

    @_safe
    def built_view(self, key: str, opts: dict | None = None) -> dict:
        """The built stage on the map: LiDAR centre line, width, grade, timing points, where the start goes."""
        from ..builds import built_view

        st = self._session.stage(key)
        if not stage_exists(st.stage_id):
            return {
                "stage_id": st.stage_id,
                "file": self._session.stage_file(st.stage_id),
                "built": False,
                "no_file": True,
            }
        # the start placemark as it is now: a start moved in the app is judged before the next build
        marks = self._session.outline(key)["marks"]
        sm = next((m for m in marks if m.get("timing") == "start"), None)
        v = built_view(st.stage_id, (sm["lon"], sm["lat"]) if sm else None)
        steps = {r["step"]: r["state"] for r in v.get("status") or []}
        # the placemarks changed since the stage file was written, or the line (saved) since the last build
        v["route_changed"] = self._route_changed(key, opts) or steps.get("route") == "stale"
        v["file"] = self._session.stage_file(st.stage_id)
        return v

    @_safe
    def ir_view(self, key: str, variant: str | None = None) -> dict:
        """The stage's Stage IR on the map: road edges from the gates, timing gates, end trigger, surfaces, steep
        steps, bridges, pacenote calls, and a summary."""
        from ..builds import ir_view

        st = self._session.stage(key)
        if not stage_exists(st.stage_id):
            return {"stage_id": st.stage_id, "exists": False}
        return ir_view(st.stage_id, variant)

    @_safe
    def pacenote_view(self, key: str) -> dict:
        """The co-driver's calls of a built stage, with the stage file's edits (Pacenotes)."""
        from ..builds import pacenote_view

        st = self._session.stage(key)
        if not stage_exists(st.stage_id):
            return {"stage_id": st.stage_id, "built": False}
        return pacenote_view(st.stage_id)

    @_safe
    def pacenote_versions(self, key: str) -> dict:
        """The named versions of the stage's pacenote edits."""
        from ..builds import pacenote_versions

        return {"versions": pacenote_versions(self._session.stage(key).stage_id)}

    @_safe
    def save_pacenote_version(self, key: str, name: str) -> dict:
        """Save: the edits shown written as a named version (<stage>.pacenotes.<name>.json beside the stage file) and put in use (the
        build reads them); returns the calls again."""
        from ..builds import pacenote_view, save_pacenotes

        sid = self._session.stage(key).stage_id
        save_pacenotes(sid, name)
        return pacenote_view(sid)

    @_safe
    def discard_pacenote_draft(self, key: str) -> dict:
        """The edits not saved dropped; returns the calls again (as saved)."""
        from ..builds import discard_pacenote_draft, pacenote_view

        sid = self._session.stage(key).stage_id
        discard_pacenote_draft(sid)
        return pacenote_view(sid)

    @_safe
    def load_pacenote_version(self, key: str, name: str) -> dict:
        """A named version put in use; returns the calls again."""
        from ..builds import load_pacenote_version, pacenote_view

        sid = self._session.stage(key).stage_id
        load_pacenote_version(sid, name)
        return pacenote_view(sid)

    @_safe
    def pacenote_guess(self, key: str, lonlat: list) -> dict:
        """A new call's direction and grade from the bend of the road at a point."""
        from ..builds import pacenote_guess

        return pacenote_guess(self._session.stage(key).stage_id, tuple(lonlat))

    @_safe
    def set_pacenote_edits(self, key: str, edits: list) -> dict:
        """The stage's pacenote edits, written to the draft beside its stage file (Save keeps them); returns the
        calls again."""
        from ..builds import change_pacenote_edits, pacenote_view

        st = self._session.stage(key)
        change_pacenote_edits(st.stage_id, edits)
        return pacenote_view(st.stage_id)

    @_safe
    def backgrounds(self) -> dict:
        """The map's imagery backgrounds: the satellite one made by the app (gui/satellite.py; its tile URL template,
        zoom range) and the countries' own (imagery providers' map_layers, each with its provider's area)."""
        from ..core import registry
        from ..sources.imagery.sentinel2 import Sentinel2
        from . import satellite
        from .files import FileServer

        if self._files is None:
            self._files = FileServer()
        url = self._files.made_url(satellite.from_path, "image/jpeg") + "{z}/{x}/{y}.jpg"
        return {
            "satellite": {
                "url": url,
                "min_zoom": satellite.MIN_ZOOM,
                "native_zoom": satellite.NATIVE_ZOOM,
                "attribution": Sentinel2.info.attribution,
            },
            "national": [
                {
                    "name": m.name,
                    "url": m.url,
                    "attribution": m.attribution,
                    "max_native_zoom": m.max_native_zoom,
                    "sharpest": m.sharpest,
                    "envelope": list(info.envelope),
                }
                for info, m in registry.map_layers()
            ],
        }

    @_safe
    def terrain_view(self, key: str) -> dict:
        """The LiDAR terrain along the route, shaded, as map overlays (served locally)."""
        from ..builds import terrain_view
        from .files import FileServer

        st = self._session.stage(key)
        if not stage_exists(st.stage_id):
            return {"stage_id": st.stage_id, "exists": False}
        v = terrain_view(st.stage_id)
        if v.get("exists"):
            if self._files is None:
                self._files = FileServer()
            for t in v["tiles"]:
                t["url"] = self._files.file_url(t.pop("path"))
        return v

    @_safe
    def surface_view(self, key: str) -> dict:
        """The road surface found from the point cloud, as map overlays (served locally)."""
        from ..builds import surface_view
        from .files import FileServer

        st = self._session.stage(key)
        if not stage_exists(st.stage_id):
            return {"stage_id": st.stage_id, "exists": False}
        v = surface_view(st.stage_id)
        if v.get("exists"):
            if self._files is None:
                self._files = FileServer()
            for t in v["tiles"]:
                t["url"] = self._files.file_url(t.pop("path"))
        return v

    @_safe
    def canopy_view(self, key: str) -> dict:
        """The canopy height (vegetation) along the route, as map overlays (served locally)."""
        from ..builds import canopy_view
        from .files import FileServer

        st = self._session.stage(key)
        if not stage_exists(st.stage_id):
            return {"stage_id": st.stage_id, "exists": False}
        v = canopy_view(st.stage_id)
        if v.get("exists"):
            if self._files is None:
                self._files = FileServer()
            for t in v["tiles"]:
                t["url"] = self._files.file_url(t.pop("path"))
        return v

    @_safe
    def pointcloud_view(self, key: str) -> dict:
        """The point cloud's ground intensity along the route, as map overlays (served locally)."""
        from ..builds import pointcloud_view
        from .files import FileServer

        st = self._session.stage(key)
        if not stage_exists(st.stage_id):
            return {"stage_id": st.stage_id, "exists": False}
        v = pointcloud_view(st.stage_id)
        if v.get("exists"):
            if self._files is None:
                self._files = FileServer()
            for t in v["tiles"]:
                t["url"] = self._files.file_url(t.pop("path"))
        return v

    @_safe
    def scene3d(self, key: str, variant: str | None = None) -> dict:
        """The 3D view of the stage's Stage IR: file URLs (served locally) and the lines to draw."""
        from ..builds import ir_scene
        from .files import FileServer

        st = self._session.stage(key)
        if not stage_exists(st.stage_id):
            return {"stage_id": st.stage_id, "exists": False}
        sc = ir_scene(st.stage_id, variant)
        if not sc.get("exists"):
            return sc
        if self._files is None:
            self._files = FileServer()
        base = self._files.url(sc.pop("dir"))
        sc["collision"] = base + sc["collision"]
        sc["vista"] = base + sc["vista"] if sc["vista"] else None
        if sc["ground"]:
            sc["ground"]["url"] = self._files.file_url(sc["ground"].pop("path"))
        return sc

    @_safe
    def codriver_voices(self) -> dict:
        """The game's co-driver voices extracted so far (acr-map-generator codriver-voice): each with the URL its
        clips are served under and their index {call: {position: [file, ...]}}."""
        from .. import codriver
        from .files import FileServer

        if self._files is None:
            self._files = FileServer()
        return {
            "voices": [
                {"voice": d.name, "url": self._files.url(d), "clips": codriver.clip_index(d)} for d in codriver.voices()
            ]
        }

    def speak(self, text: str, voice: str | None = None) -> dict:
        """The 3D drive's co-driver: text read aloud with the system's voice (one by name, if given)."""
        from .speech import speak

        return speak(text, voice)

    def voices(self) -> dict:
        """The system's voices for the co-driver, and the Piper voices that could be fetched (Linux)."""
        from .speech import piper_to_fetch, voices

        return {"voices": voices(), "fetch": piper_to_fetch()}

    @_safe
    def fetch_voices(self) -> dict:
        """Fetch the default Piper voices (about 60 MB each) into the app data folder; -> the voices then."""
        from .. import tts
        from .speech import voices

        fetched = tts.download()
        names = {v["id"]: v["name"] for v in tts.installed()}
        return {"voices": voices(), "fetched": [names.get(v, v) for v in fetched]}

    def stop_speaking(self) -> None:
        from .speech import stop

        stop()

    def page_error(self, message: str) -> None:
        """A script error in the page, printed to the console (where the GUI was started)."""
        print(f"[page] {message}", flush=True)

    @_safe
    def log(self) -> dict:
        """Log lines since the last call (OSM download, matching)."""
        if not self._session:
            return {"lines": []}
        lines, self._session.log[:] = list(self._session.log), []
        return {"lines": lines}
