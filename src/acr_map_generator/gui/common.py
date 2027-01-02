"""What the pages of both apps call, ACR Map Generator's (gui/api.py) and ACRMG Hub's: the settings they share
(language, colours, the game's folder, the builder's work folder) and the install job that runs. Every call returns
plain data; errors come back as {"error": message} so the page can show them."""

from __future__ import annotations

import re
import traceback
from pathlib import Path

from ..core.english import in_english


def _safe(fn):
    def call(self, *args):
        try:
            return fn(self, *args)
        except Exception as e:  # shown in the page; the traceback to the console and, short, to the app's Log
            traceback.print_exc()
            msg = e.args[0] if isinstance(e, KeyError) and e.args else str(e)
            self._errors.extend(error_lines(fn.__name__, e))
            return {"error": in_english(str(msg)) or type(e).__name__}

    call.__name__ = fn.__name__
    call.__doc__ = fn.__doc__
    return call


def error_lines(call: str, e: BaseException, frames: int = 4) -> list[str]:
    """An error of a call from the page, for the app's Log (what a bug report pastes): the call, the last frames as
    file name, line and function (no folders: the user's name stays out of a report), the error's type and message."""
    tb = traceback.extract_tb(e.__traceback__)[-frames:]
    where = [f"  at {Path(f.filename).name}:{f.lineno} {f.name}" for f in tb]
    return [in_english(f"error in {call}: {type(e).__name__}: {e}"), *where]


def _app_info(name: str = "ACR Map Generator") -> dict:
    """Name, version, summary, author (no email), repository and licence, from the package's metadata."""
    from importlib import metadata

    from ..core.paths import app_version

    try:
        md = metadata.metadata("acr-map-generator")
    except metadata.PackageNotFoundError:  # running from a source tree that is not installed
        return {"name": name, "version": "", "repository": REPOSITORY}
    urls = dict(u.split(", ", 1) for u in md.get_all("Project-URL") or [] if ", " in u)
    author = md.get("Author") or (md.get("Author-email") or "").split("<")[0].strip()
    return {
        "name": name,
        "version": app_version(),
        "summary": md.get("Summary", ""),
        "author": author,
        "repository": urls.get("Repository", REPOSITORY),
        "license": md.get("License-Expression") or md.get("License", ""),
    }


REPOSITORY = "https://github.com/icq4ever/ACRMapGenerator"


LOCALES = Path(__file__).parent / "web" / "locales"  # the app's text, a folder per language (gui/web/i18n.js)
LANGUAGE_SETTING = "language"  # settings.json: the code of the app's language (English when not set)


def languages() -> list[str]:
    """The codes of the languages the app's text is in: a folder each in gui/web/locales, with its app.json."""
    return sorted(p.parent.name for p in LOCALES.glob("*/app.json"))


def _language() -> str:
    """The app's language as chosen in Settings; English when none is chosen or the app no longer has it."""
    from ..core import paths

    code = paths.load_settings().get(LANGUAGE_SETTING)
    return code if code in languages() else "en"


THEME_SETTING = "theme"  # settings.json: the app's colours, one of THEMES (the system's when not set)
THEMES = ("system", "light", "dark")


def _theme() -> str:
    """The app's colours as chosen in Settings; the system's when none is chosen."""
    from ..core import paths

    theme = paths.load_settings().get(THEME_SETTING)
    return theme if theme in THEMES else "system"


class AppApi:
    """Subclasses give settings() and _busy()."""

    _client = "acrmg"  # core/account.py: whose login to ACRMG Hub it is

    def __init__(self):
        self._login = None  # the running or last account.Login
        self._window = None  # set by app.py; underscore: not exposed to the page
        self._install = None  # the running or last install.InstallJob
        self._errors = []  # list[str]: errors since the Log last read them (error_lines)

    def settings(self) -> dict:
        raise NotImplementedError

    def _busy(self) -> None:
        """RuntimeError while something runs that an install must wait for."""
        raise NotImplementedError

    def _log(self):
        return print

    def open_url(self, url: str) -> None:
        """A web link in the system browser (not in the app's window); http(s) only."""
        import webbrowser

        if str(url).startswith(("https://", "http://")):
            webbrowser.open(url)

    @_safe
    def set_language(self, code: str) -> dict:
        """Settings: the language of the app's text (one the app has a folder for, gui/web/locales/<code>/), kept
        for the next start; the page changes to it at once itself (i18n.js setLanguage)."""
        from ..core import paths

        code = str(code)
        if code not in languages():
            raise ValueError(f"no such language: {code!r} (the app has {', '.join(languages())})")
        s = paths.load_settings()
        s[LANGUAGE_SETTING] = code
        paths.save_settings(s)
        return self.settings()

    @_safe
    def set_theme(self, theme: str) -> dict:
        """Settings: the app's colours (THEMES), kept for the next start; the page changes to them itself (theme.js)."""
        from ..core import paths

        if theme not in THEMES:
            raise ValueError(f"no such theme: {theme!r} ({', '.join(THEMES)})")
        s = paths.load_settings()
        s[THEME_SETTING] = theme
        paths.save_settings(s)
        return self.settings()

    def _install_settings(self) -> dict:
        """The game's folder and the builder's work folder (8 · Install), as chosen and as found."""
        from .. import install
        from ..core import paths

        s = paths.load_settings()
        game = install.game_dir()
        work = install.work_dir()
        return {
            "acr_dir": str(game) if game else "",
            "acr_dir_chosen": bool(s.get("acr_dir")),
            "builder_work": str(work) if work else "",
            "builder_work_problem": install.work_problem(work, game) or "",
        }

    @_safe
    def choose_acr_dir(self) -> dict | None:
        """The Assetto Corsa Rally folder, chosen by the user (the folder with acr/ in it)."""
        import webview

        from .. import install

        game = install.game_dir()
        chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(game or Path.home()))
        if not chosen:
            return None
        return self.set_acr_dir(chosen if isinstance(chosen, str) else chosen[0])

    @_safe
    def set_acr_dir(self, folder: str | None) -> dict:
        """The game's folder (None: found in the Steam libraries again)."""
        from ..codriver import BANK
        from ..core import paths

        s = paths.load_settings()
        if folder:
            if not (Path(folder) / BANK).exists():
                raise ValueError(f"{folder} is not an Assetto Corsa Rally folder (no {BANK.parts[0]}/Content in it)")
            s["acr_dir"] = str(Path(folder).resolve())
        else:
            s.pop("acr_dir", None)
        paths.save_settings(s)
        return self.settings()

    @_safe
    def choose_builder_work(self) -> dict | None:
        """The builder's work folder, chosen by the user: on the game's drive."""
        import webview

        from .. import install

        work, game = install.work_dir(), install.game_dir()
        # in the current one, made if need be: from a folder above, Select Folder at once would choose that (#338)
        start = Path(Path(game).resolve().anchor) if game else Path.home()
        if work:
            try:
                work.mkdir(parents=True, exist_ok=True)
                start = work
            except OSError:  # its drive is not there
                pass
        chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(start))
        if not chosen:
            return None
        return self.set_builder_work(chosen if isinstance(chosen, str) else chosen[0])

    @_safe
    def set_builder_work(self, folder: str | None) -> dict:
        """The builder's work folder (None: the default). It must be on the game's drive (the builder hard-links the
        game's files) and outside the app's folder. What is in the old one (tools, mappings, builds) stays there; the stages in the game are taken
        into the new one too (install.bring_along), or its first install would take them out of the game."""
        from .. import install
        from ..core import paths

        if self._install and self._install.running:
            raise RuntimeError("an install is running: change the folder once it is done")
        s = paths.load_settings()
        if folder:
            work = Path(folder).resolve()
            problem = install.work_problem(work, install.game_dir())
            if problem:
                raise ValueError(problem)
            if work == Path(work.anchor):
                raise ValueError(f"{work} is a whole drive: choose a folder on it, or make one")
            install.bring_along(install.work_dir(), work, install.game_dir())  # first: a failure changes nothing
            s["builder_work"] = str(work)
        else:
            s.pop("builder_work", None)
        paths.save_settings(s)
        return self.settings()

    @_safe
    def install_fix(self, what: str) -> dict:
        """Make a missing piece the builder needs: "mappings" or "extract" (install.fix_job)."""
        from .. import install

        self._busy()
        self._install = install.fix_job(what, log=self._log()).start()
        return self._install.snapshot()

    def game_running(self) -> bool:
        """Whether the game is open: the page asks again and again while 8 · Install is shown."""
        from .. import install

        return install.game_running()

    def install_status(self) -> dict | None:
        return self._install.snapshot() if self._install else None

    def install_cancel(self) -> None:
        """Stop the install's step (the install into ~mods itself, once started, is let finish)."""
        if self._install:
            self._install.cancel()

    # --- the account on ACRMG Hub (core/account.py; the page's part: web/account.js) ---

    def _account(self, call=None) -> dict:
        """{"account": {"id", "handle", "name"} or None, "login": Login.snapshot() or None}; `call` first, whose
        AccountError comes back as "failed": its code."""
        from ..core import account

        out = {}
        try:
            out = (call() if call else None) or {}
        except account.AccountError as e:
            out = {"failed": e.code}
        login = self._login.snapshot() if self._login else None
        return {"account": account.account(self._client), "login": login, **out}

    @_safe
    def account_state(self) -> dict:
        return self._account()

    @_safe
    def account_login(self, lang: str = "en") -> dict:
        """The hub's login page in the system's browser; account_state then says how it goes."""
        from ..core import account

        if not (self._login and self._login.running):
            self._login = account.Login(self._client, lang if re.fullmatch(r"[a-z]{2}", str(lang)) else "en").start()
        return self._account()

    @_safe
    def account_cancel(self) -> dict:
        if self._login:
            self._login.cancel()
        return self._account()

    @_safe
    def account_refresh(self) -> dict:
        from ..core import account

        return self._account(lambda: account.refresh(self._client) and None)

    @_safe
    def account_rename(self, name: str) -> dict:
        from ..core import account

        return self._account(lambda: account.rename(self._client, str(name)) and None)

    @_safe
    def account_logout(self) -> dict:
        """With "told": False when the hub could not be told; the login is off this PC all the same."""
        from ..core import account

        return self._account(lambda: {"told": account.logout(self._client)})

    @_safe
    def account_delete(self) -> dict:
        """The account itself deleted, on the hub."""
        from ..core import account

        return self._account(lambda: account.delete(self._client) or {"deleted": True})

    def page_error(self, message: str) -> None:
        """An error the page shows (a script's, or a call's it reports), printed to the console (where the GUI was
        started) and kept for the app's Log."""
        print(f"[page] {message}", flush=True)
        self._errors.append(f"[page] {message}")
