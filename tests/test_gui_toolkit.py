"""What the window is drawn with on Linux (gui/app.py window_toolkit): GTK, else Qt, else a message."""

from __future__ import annotations

import pytest

from acr_map_generator.gui import app


def fails(error):
    def load():
        raise error

    return load


@pytest.fixture(autouse=True)
def linux_with_both(monkeypatch):
    monkeypatch.setattr(app.sys, "platform", "linux")
    monkeypatch.delenv("PYWEBVIEW_GUI", raising=False)
    monkeypatch.delenv("KDE_FULL_SESSION", raising=False)
    monkeypatch.setattr(app, "_load_qt", lambda: None)
    monkeypatch.setattr(app, "_load_gtk", lambda: None)


def test_pywebviews_own_order(monkeypatch):
    assert app.window_toolkit() == "gtk"
    monkeypatch.setenv("PYWEBVIEW_GUI", "QT")
    assert app.window_toolkit() == "qt"
    monkeypatch.delenv("PYWEBVIEW_GUI")
    monkeypatch.setenv("KDE_FULL_SESSION", "true")
    assert app.window_toolkit() == "qt"
    monkeypatch.setenv("PYWEBVIEW_GUI", "gtk")
    assert app.window_toolkit() == "gtk"


def test_the_other_one_where_the_first_does_not_load(monkeypatch):
    monkeypatch.setattr(app, "_load_gtk", fails(ValueError("no WebKit2")))
    assert app.window_toolkit() == "qt"
    monkeypatch.setattr(app, "_load_gtk", lambda: None)
    monkeypatch.setattr(app, "_load_qt", fails(ImportError("no Qt")))
    monkeypatch.setenv("PYWEBVIEW_GUI", "qt")
    assert app.window_toolkit() == "gtk"


def test_neither_ends_with_the_reasons_and_what_to_install(monkeypatch):
    monkeypatch.setattr(app, "_load_qt", fails(ImportError("libEGL.so.1: cannot open shared object file")))
    monkeypatch.setattr(app, "_load_gtk", fails(ValueError("Namespace WebKit2 not available")))
    with pytest.raises(SystemExit) as e:
        app.window_toolkit()
    for text in ("libEGL.so.1", "Namespace WebKit2 not available", "--extra gui"):
        assert text in str(e.value)


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_elsewhere_pywebview_chooses(monkeypatch, platform):
    monkeypatch.setattr(app.sys, "platform", platform)
    monkeypatch.setattr(app, "_load_qt", lambda: pytest.fail("not tried"))
    assert app.window_toolkit() is None
