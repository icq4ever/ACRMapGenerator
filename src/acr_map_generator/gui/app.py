"""The GUI window: `acr-map-generator-gui [project | route file]` (a project: its folder or its .acrmg; another
folder: the route file in it). ACRMG_GUI_DEBUG=1 opens the web inspector."""

from __future__ import annotations

import os
import sys
from pathlib import Path

WEB = Path(__file__).parent / "web"
ICON = Path(__file__).parent / "icon.ico"  # from assets/icon/acrmg.svg (16-24 px: acrmg-small.svg)


def initial_file(arg: str) -> str | None:
    """The file to open at start: a project (its folder or its .acrmg) or a route file as given, or for another
    folder the route file in it."""
    from ..core.stage import is_project

    if not Path(arg).is_dir() or is_project(Path(arg)):
        return arg
    from ..session import route_file_in

    found = route_file_in(arg)
    if found is None:
        print(f"{arg}: no route file in it, or several (.kml, .kmz, .gpx, .geojson): open one in the app")
        return None
    return str(found)


def main() -> None:
    try:
        import webview
    except ImportError:
        sys.exit("the GUI needs pywebview: uv run --extra gui acr-map-generator-gui")
    gui = window_toolkit()
    from ..cli import migrate_old_work
    from . import handover
    from .api import Api

    file = initial_file(sys.argv[1]) if len(sys.argv) > 1 else None
    if file and handover.hand_over(file):
        return  # the window that is open opens it

    migrate_old_work()  # before anything reads the projects
    api = Api(file)
    window = webview.create_window(
        window_title(), str(WEB / "index.html"), js_api=api, width=1400, height=900, min_size=(900, 600)
    )
    api._window = window
    stay_on_page(window)
    window.events.closing += lambda: confirm_close(api)
    window.events.closed += lambda: setattr(api, "_closed", True)
    handover.listen(handover.taker(api))
    clean_play()
    from . import tile_cache

    tile_cache.prune_in_background()  # the map's tile cache under its size
    alone = wait_for_port(webview.settings["DEFAULT_HTTP_PORT"])
    clear_web_cache(storage_dir(), alone)
    webview.start(
        gui=gui,
        http_server=True,
        icon=str(ICON),
        debug=os.environ.get("ACRMG_GUI_DEBUG") == "1",
        private_mode=False,  # keeps per-viewer settings (panel width) between runs
        storage_path=str(storage_dir()),  # the app's own browser data: not shared with other WebView2 windows
    )
    clean_play()  # closed in the seconds the game was opening
    end_calls()


def end_calls() -> None:
    """Once the window has closed: the page's calls going on end, a Save for one, then the app does. pywebview answers the
    page from the call's thread, and can wait for ever for a window that closed meanwhile: when only such threads are
    left, the process ends here, as Python would wait for them."""
    import threading
    import time

    while True:
        calls = [th for th in threading.enumerate() if not th.daemon and th is not threading.main_thread()]
        if not calls:
            return
        frames = sys._current_frames()
        if all(_answers_the_page(frames.get(th.ident)) for th in calls):
            for out in (sys.stdout, sys.stderr):
                if out is not None:  # None: the packaged app, which has no console
                    out.flush()
            os._exit(0)
        time.sleep(0.05)


def _answers_the_page(frame) -> bool:
    """Whether a thread, by its innermost frame, is in pywebview's evaluate_js."""
    while frame is not None:
        if frame.f_code.co_name == "evaluate_js" and frame.f_globals.get("__name__", "").split(".")[0] == "webview":
            return True
        frame = frame.f_back
    return False


def stay_on_page(window) -> None:
    """Windows: the web view goes to no other address than the page's own server. pywebview gives whatever page is in the
    window the app's calls, reading and writing files among them. Elsewhere the page sees to it itself
    (web/only_this_page.js). ACRMG Hub's window too."""
    from urllib.parse import urlsplit

    def same(url: str) -> bool:
        here, there = urlsplit(window.real_url or ""), urlsplit(url)
        return url == "about:blank" or (there.scheme, there.netloc) == (here.scheme, here.netloc)

    def starting(_sender, args) -> None:
        if not same(str(args.Uri)):
            args.Cancel = True

    def guard() -> None:
        view = getattr(getattr(window.native, "browser", None), "webview", None)
        if hasattr(view, "NavigationStarting"):
            view.NavigationStarting += starting

    window.events.loaded += once(guard)


def once(call):
    """`call` the first time only: the page's loaded event comes again with each reload."""
    done = []

    def run() -> None:
        if not done:
            done.append(True)
            call()

    return run


def window_toolkit() -> str | None:
    """Linux: what pywebview draws the window with, "gtk" or "qt" (what `--extra gui` installs), in pywebview's own order:
    GTK first, Qt first on KDE; PYWEBVIEW_GUI asks for one first. Tried here because pywebview logs a traceback for the
    one that is missing. Ends the app, saying what to install, where neither loads. None elsewhere: pywebview's own
    choice."""
    if not sys.platform.startswith("linux"):
        return None
    probes = {"qt": _load_qt, "gtk": _load_gtk}
    first = os.environ.get("PYWEBVIEW_GUI", "").lower()
    if first not in probes:
        first = "qt" if "KDE_FULL_SESSION" in os.environ else "gtk"
    order = sorted(probes, key=lambda name: name != first)
    why = []
    for name in order:
        try:
            probes[name]()
            return name
        except (ImportError, ValueError) as e:  # ValueError: gi without the library asked for
            why.append(f"  {name}: {e}")
    sys.exit(
        "the GUI needs Qt WebEngine or GTK 3 with WebKit2, and neither could be loaded:\n"
        + "\n".join(why)
        + "\nTo install Qt WebEngine: uv run --extra gui acr-map-generator-gui"
    )


# Not webview.platforms.qt / .gtk: those read the storage folder as they are imported, before webview.start sets it.
def _load_qt() -> None:
    import qtpy.QtWebEngineWidgets  # noqa: F401


def _load_gtk() -> None:
    import gi

    gi.require_version("Gtk", "3.0")
    try:
        gi.require_version("WebKit2", "4.1")
    except ValueError:
        gi.require_version("WebKit2", "4.0")
    from gi.repository import Gtk, WebKit2  # noqa: F401


def clean_play() -> None:
    from ..install import play

    play.clean_left()


def wait_for_port(port: int, seconds: float = 3.0) -> bool:
    """Wait until nothing answers on the page's port: an app just closed may still be going. Windows lets the new one
    share the port, so some of its page would be asked of the old one and lost as that ends (the page then showed the
    keys of its texts). False when it is still taken after `seconds`: another window is open, and both work."""
    import socket
    import time

    end = time.monotonic() + seconds
    while True:
        with socket.socket() as s:
            s.settimeout(0.2)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.1)


def window_title() -> str:
    """The window's title: the app and its version ("ACRMapGenerator v0.13.0"), the name alone where it has none."""
    from ..core import paths

    version = paths.app_version()
    return f"ACRMapGenerator v{version}" if version else "ACRMapGenerator"


def closing_need(api) -> dict | None:
    """What closing would stop or lose (#542): {"running", "installing": a build or an install going on, "packing": a
    stage pack being written, "drawing": the stage whose line is being drawn, "edited": 1 · Route's edits not saved,
    "drafts": {"pacenotes", "terrain": stage ids, "menu"}}; None when nothing."""
    job = getattr(api, "_job", None)
    inst = getattr(api, "_install", None)
    pack = getattr(api, "_pack", None)
    session = getattr(api, "_session", None)
    edited = list(session.edited) if session else []
    if session is not None and getattr(session, "location_edited", False):
        edited.insert(0, "the location")
    try:
        drafts = api._drafts() if session else {}
    except Exception:  # noqa: BLE001 - never stop the window closing over this
        drafts = {}
    need = {
        "running": bool(job and job.running),
        "installing": bool(inst and inst.running and not getattr(inst, "goes_on", False)),  # on another PC, it goes on
        "packing": bool(pack and pack.running),
        "drawing": getattr(api, "_drawing", ""),
        "edited": edited,
        "drafts": {k: drafts.get(k, d) for k, d in (("pacenotes", []), ("terrain", []), ("menu", False))},
    }
    d = need["drafts"]
    going = need["running"] or need["installing"] or need["packing"] or need["drawing"]
    if going or edited or any(d.values()):
        return need
    return None


def confirm_close(api) -> bool:
    """On closing: with nothing to stop or lose it closes. Else the page asks, in the app's own dialog (askClose:
    Save, Don't save or Cancel, #542; a build or an install running is said too), and closes the window itself
    (Api.close_app) once answered; this returns False meanwhile. Where the page cannot ask (no window, or it does not
    answer), the system's box asks instead (confirm_close_natively). False keeps the window open."""
    if getattr(api, "_may_close", False):
        return True
    need = closing_need(api)
    if need is None:
        return True
    if getattr(api, "_window", None) is None or getattr(api, "_ask_natively", False):
        api._ask_natively = False
        return confirm_close_natively(api, need)
    import threading

    # off the closing handler's thread: evaluate_js waits for the GUI thread, which runs this handler (Qt)
    threading.Thread(target=_ask_page, args=(api, need), daemon=True).start()
    return False


PAGE_ANSWERS_S = 5.0  # a page that has not put its close dialog up by then is taken as not answering


def _ask_page(api, need: dict) -> None:
    """The page asks (askClose returns true once its dialog is up). A page that cannot (not loaded, broken, or not
    answering within PAGE_ANSWERS_S: evaluate_js has no time limit of its own): on Windows the system's box asks
    now, the window closing as answered; elsewhere (Qt: its boxes only on the GUI thread) the next click on close
    asks with it (confirm_close)."""
    import json
    import threading

    got = []

    def run():
        try:
            got.append(api._window.evaluate_js(f"typeof askClose === 'function' && askClose({json.dumps(need)})"))
        except Exception:  # noqa: BLE001 - the page cannot ask: the system's box does
            got.append(False)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(PAGE_ANSWERS_S)
    if got and got[0] is True:
        return
    if sys.platform != "win32":
        api._ask_natively = True
        return
    if confirm_close_natively(api, need):
        api.close_app()


def confirm_close_natively(api, need: dict) -> bool:
    """The close question in the system's message box: Yes (save), No (drop, the temporary files too), Cancel; with
    nothing unsaved, a build or an install running or a line being drawn, OK / Cancel. True: close (saved or dropped)."""
    lines = []
    if need["installing"]:
        lines.append("An install is running. Closing now may leave it unfinished: install the stage again next time.")
    if need["running"]:
        lines.append(
            "A build is running. Closing stops it where it is: what it fetched so far is kept, and the next Update"
            " goes on from there."
        )
    if need["drawing"]:
        lines.append(f"The line of {need['drawing']} is still being drawn. Closing throws it away.")
    d = need["drafts"]
    what = []
    if need["edited"]:
        what.append(f"Route edits: {', '.join(need['edited'])}")
    if d["pacenotes"]:
        what.append(f"Pacenotes: {', '.join(d['pacenotes'])}")
    if d["terrain"]:
        what.append(f"Terrain: {', '.join(d['terrain'])}")
    if d["menu"]:
        what.append("7 · Menu's pictures")
    if not what:
        lines.append("Close anyway?")
        return ask("ACR Map Generator", "\n\n".join(lines))
    lines.append("Changes not saved:\n" + "\n".join(f"  {w}" for w in what))
    lines.append(
        "Save them before closing?\n\nYes: save, then close.\nNo: drop them, then close.\nCancel: keep the window open."
    )
    answer = ask_save("ACR Map Generator", "\n\n".join(lines))
    if answer == "cancel":
        return False
    if answer == "discard":
        try:
            api.discard_unsaved()
        except Exception:  # noqa: BLE001 - closing as asked; what is left is asked about at the next open
            pass
        return True
    if answer is None:  # no box to ask with: closes, and the next open asks about what is left
        return True
    r = api.save()
    if not r.get("error") and "confirm_move" not in r and "confirm_overwrite" not in r:
        return True
    why = r.get("error") or (
        "a renamed location or stage moves its files: Save in the app says what moves."
        if "confirm_move" in r
        else f"a project is saved there already ({r['confirm_overwrite']}): Save in the app asks first."
    )
    tell("ACR Map Generator", f"Not saved: {why}\n\nThe window stays open.")
    return False


def ask(title: str, text: str) -> bool:
    """OK / Cancel, as a native message box: Windows' own, or Qt's where the window is Qt (Linux); elsewhere always
    OK. Qt runs the closing handler on its GUI thread, so the box is shown here directly: pywebview's own
    create_confirmation_dialog waits for that same thread and would never return."""
    if sys.platform == "win32":
        import ctypes

        MB_OKCANCEL, MB_ICONWARNING, MB_TOPMOST, IDOK = 0x1, 0x30, 0x40000, 1
        return ctypes.windll.user32.MessageBoxW(None, text, title, MB_OKCANCEL | MB_ICONWARNING | MB_TOPMOST) == IDOK
    box = _qt_box()
    if box is None:
        return True
    buttons = box.StandardButton
    return box.warning(None, title, text, buttons.Ok | buttons.Cancel, buttons.Ok) == buttons.Ok


def ask_save(title: str, text: str) -> str | None:
    """Save the changes? "save", "discard" or "cancel", as a native message box (as `ask`): Windows' Yes / No /
    Cancel, Qt's Save / Discard / Cancel. None where there is no box to ask with."""
    if sys.platform == "win32":
        import ctypes

        MB_YESNOCANCEL, MB_ICONWARNING, MB_TOPMOST, IDYES, IDNO = 0x3, 0x30, 0x40000, 6, 7
        got = ctypes.windll.user32.MessageBoxW(None, text, title, MB_YESNOCANCEL | MB_ICONWARNING | MB_TOPMOST)
        return {IDYES: "save", IDNO: "discard"}.get(got, "cancel")
    box = _qt_box()
    if box is None:
        return None
    buttons = box.StandardButton
    text = text.replace("Yes: save", "Save: save").replace("No: drop", "Discard: drop")
    got = box.warning(None, title, text, buttons.Save | buttons.Discard | buttons.Cancel, buttons.Save)
    return {buttons.Save: "save", buttons.Discard: "discard"}.get(got, "cancel")


def tell(title: str, text: str) -> None:
    """A native message box with OK only (as `ask`); nothing where there is no box."""
    if sys.platform == "win32":
        import ctypes

        MB_OK, MB_ICONWARNING, MB_TOPMOST = 0x0, 0x30, 0x40000
        ctypes.windll.user32.MessageBoxW(None, text, title, MB_OK | MB_ICONWARNING | MB_TOPMOST)
        return
    box = _qt_box()
    if box is not None:
        box.warning(None, title, text)


def _qt_box():
    """Qt's QMessageBox where the window is Qt and running; else None."""
    try:
        from qtpy.QtWidgets import QApplication, QMessageBox
    except ImportError:
        return None
    return QMessageBox if QApplication.instance() is not None else None


def storage_dir() -> Path:
    """The window's browser data folder: webview/ in the app cache (core/paths.py; ACRMG_GUI_STORAGE overrides). The
    one of 0.2.0 (webview/ in the app data folder) moves there, with the viewer's settings in it."""
    if os.environ.get("ACRMG_GUI_STORAGE"):
        return Path(os.environ["ACRMG_GUI_STORAGE"])
    from ..core.paths import app_data_dir, cache_dir

    path, old = cache_dir() / "webview", app_data_dir() / "webview"
    if old.is_dir() and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            old.rename(path)
        except OSError:  # in use, or on another drive: keep using it
            return old
    path.mkdir(parents=True, exist_ok=True)
    return path


def qt_cache_dir() -> Path:
    """Where Qt WebEngine keeps the window's cached page files on Linux: the user's cache folder, by the name the app was
    started with (Qt's own default: pywebview's storage_path moves the settings only)."""
    import platformdirs

    return platformdirs.user_cache_path(Path(sys.argv[0]).name, appauthor=False) / "QtWebEngine" / "pywebview"


def clear_web_cache(storage: Path, alone: bool = True) -> None:
    """Drop the window's cached page files (HTML, scripts, styles) so a changed app never mixes old and new ones;
    the per-viewer settings (Local Storage) stay. A cache folder another window still uses (its files open) is left
    whole: deleting part of it corrupts it, and the page then fails to load its own scripts (ERR_CACHE_READ_FAILURE).
    Each folder is first moved aside in one step, then deleted. Linux moves a folder in use all the same: Qt's and
    GTK's are cleared only with no other window open (alone)."""
    _clear_cache(storage / "EBWebView" / "Default", ("Cache", "Code Cache", "GPUCache"))
    if sys.platform == "linux" and alone:
        _clear_cache(qt_cache_dir(), ("Cache",))
        _clear_cache(storage / "cache", ("WebKitCache",))  # GTK's


def _clear_cache(base: Path, names: tuple[str, ...]) -> None:
    import shutil

    for old in base.glob("*.old-*"):  # left over from a run that could not delete them
        shutil.rmtree(old, ignore_errors=True)
    for name in names:
        d = base / name
        if not d.exists():
            continue
        aside = base / f"{name}.old-{os.getpid()}"
        try:
            d.rename(aside)  # fails (nothing changed) while another window has files in it open
        except OSError:
            print(f"web cache {name!r} in use by another window: kept")
            continue
        shutil.rmtree(aside, ignore_errors=True)


if __name__ == "__main__":
    main()
