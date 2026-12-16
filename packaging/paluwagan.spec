# PyInstaller spec – builds a portable "Tugma" folder (Windows: .exe, macOS: .app).
# Build from the project folder:   pyinstaller packaging/paluwagan.spec --noconfirm
# PyInstaller can't cross-build: build the Windows app on Windows (see build_windows.bat).
import os
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent
NAME = os.environ.get("TUGMA_APP_NAME", "Tugma")   # build_mac.command sets "(Intel Mac)"

datas = [(str(ROOT / "paluwagan" / "gui" / "static"), "paluwagan/gui/static")]
binaries, hidden = [], []
for pkg in ("pypdfium2", "pypdfium2_raw", "webview"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h
if sys.platform.startswith("win"):
    hidden += ["clr", "webview.platforms.edgechromium", "webview.platforms.winforms"]
elif sys.platform == "darwin":
    hidden += ["webview.platforms.cocoa"]

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT)],
    binaries=binaries, datas=datas, hiddenimports=hidden,
    # the older terminal version isn't part of the portable app
    excludes=["textual", "paluwagan.tui", "tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "gi", "cefpython3"],
    noarchive=False,
)
pyz = PYZ(a.pure)
icon = ROOT / "packaging" / ("icon.ico" if sys.platform.startswith("win") else "icon.icns")
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name=NAME, console=False,            # a window app, no black console box
    icon=str(icon) if icon.exists() else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME)
if sys.platform == "darwin":
    app = BUNDLE(coll, name=f"{NAME}.app", icon=str(icon) if icon.exists() else None,
                 bundle_identifier="local.tugma.app",
                 info_plist={"NSHighResolutionCapable": True})
