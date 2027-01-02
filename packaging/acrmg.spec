# PyInstaller spec of the Windows package: one folder with the window (ACRMapGenerator.exe) and the command line
# (acr-map-generator.exe). Run from the repository root (CI: .github/workflows/release.yml):
#
#   uv run --extra gui --with pyinstaller pyinstaller --noconfirm packaging/acrmg.spec
#
# Next to the programs, in _internal\ (paths.INSTALL_DIR there):
# - acr_map_generator\: the package's sources, not only its bytecode: the pipeline hashes each step's .py files to
#   know which steps are out of date (pipeline._code_hash), and the window serves gui\web\.
# - builder\, tools\, locations\_template.toml, examples\: as in the source tree (builder\ without work\ or build
#   output). Its tools, finished, are put into _internal\prebuilt\ by the workflow afterwards (packaging/prebuilt.ps1);
#   a package made without them builds its tools on the user's PC (.NET SDK, cargo), as the source tree does.
# The workflow puts the licences next to the programs, where they are seen.

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent  # noqa: F821 - set by PyInstaller
SKIP_DIRS = {"work", "bin", "obj", "target", "node_modules", ".git", "__pycache__"}


def tree(src: str, dest: str) -> list[tuple[str, str]]:
    """Every file under ROOT/src as (file, its folder under dest), without build output or caches."""
    out = []
    for folder, dirs, files in os.walk(ROOT / src):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel = Path(folder).relative_to(ROOT / src)
        out += [(str(Path(folder) / f), str(Path(dest) / rel)) for f in files if not f.endswith((".pyc", ".pyo"))]
    return out


datas = (
    tree("src/acr_map_generator", "acr_map_generator")
    + tree("builder", "builder")
    + tree("tools", "tools")
    + tree("examples", "examples")
    + [(str(ROOT / "locations" / "_template.toml"), "locations")]
    + copy_metadata("acr-map-generator")  # app_version(), the IR's generator version
    + collect_data_files("tzdata")  # the sky's time zone (install._zones)
    + collect_data_files("pyproj")  # proj.db
    + collect_data_files("rasterio")  # GDAL data
    + collect_data_files("webview")  # pywebview's js and the WebView2 loader
)

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "gui.py"), str(ROOT / "packaging" / "cli.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=collect_submodules("acr_map_generator") + collect_submodules("rasterio")
    + collect_submodules("zeroconf")  # compiled: its imports are not seen
    + ["webview.platforms.edgechromium"],
    excludes=["tkinter", "PySide6", "PyQt5", "PyQt6", "IPython", "pytest"],
)
pyz = PYZ(a.pure)  # noqa: F821

ICON = str(ROOT / "src" / "acr_map_generator" / "gui" / "icon.ico")
# Python's UTF-8 mode in both programs: files, pipes and the console in UTF-8, whatever the Windows code page
UTF8 = [("X utf8_mode=1", None, "OPTION")]
gui = EXE(  # noqa: F821
    pyz,
    [s for s in a.scripts if s[0] != "cli"],  # the runtime hooks and gui.py
    UTF8,
    exclude_binaries=True,
    name="ACRMapGenerator",
    icon=ICON,
    console=False,
)
cli = EXE(  # noqa: F821
    pyz,
    [s for s in a.scripts if s[0] != "gui"],
    UTF8,
    exclude_binaries=True,
    name="acr-map-generator",
    icon=ICON,
    console=True,
)
COLLECT(  # noqa: F821
    gui,
    cli,
    a.binaries,
    a.datas,
    name="ACRMapGenerator",
)
