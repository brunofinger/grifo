# PyInstaller spec for Grifo.exe (one folder, no console). Build with scripts/build-windows.ps1.
# ruff: noqa
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent

# Qt modules Grifo never imports; leaving them out keeps dist/Grifo small.
EXCLUDES = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.Qt3DCore",
    "PySide6.QtMultimedia",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtPdf",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "tkinter",
]

# Windows OCR. The winrt packages load each other from compiled code, which PyInstaller may
# miss, so every one is named here.
WINRT = [
    "winrt.runtime",
    "winrt.system",
    "winrt.windows.foundation",
    "winrt.windows.foundation.collections",
    "winrt.windows.globalization",
    "winrt.windows.graphics.imaging",
    "winrt.windows.media.ocr",
    "winrt.windows.storage.streams",
]

# UI Automation (selection bar). comtypes generates its wrapper for UIAutomationCore.dll at
# run time, which needs its code generator: every comtypes module is bundled.
COMTYPES = [
    "grifo.adapters.windows.uia",
    *collect_submodules("comtypes", filter=lambda name: ".test" not in name),
]

a = Analysis(
    [str(ROOT / "packaging" / "grifo_entry.py")],
    pathex=[str(ROOT / "src")],
    excludes=EXCLUDES,
    # Action icons (SVG, Tabler, MIT), read at run time by grifo.ui.icon.
    datas=[(str(ROOT / "src" / "grifo" / "ui" / "assets"), "grifo/ui/assets")],
    hiddenimports=["PySide6.QtSvg", "grifo.adapters.windows.ocr", *WINRT, *COMTYPES],
    noarchive=False,
)
# Qt files Grifo does not need: the virtual keyboard (pulls in Quick/QML), the PDF image
# plugin (pulls in Qt PDF), software OpenGL, Qt's own TLS (httpx uses Python's ssl),
# translations (the UI is English), the non-Windows platform plugins and the fake voice.
DROP = (
    "opengl32sw.dll",
    "qtvirtualkeyboardplugin",
    "Qt6VirtualKeyboard",
    "Qt6Quick",
    "Qt6Qml",
    "Qt6Pdf",
    "imageformats\\qpdf",
    "PySide6\\translations",
    "\\tls\\",
    "networkinformation",
    "qdirect2d",
    "qoffscreen",
    "qminimal",
    "qtexttospeech_mock",
)


def keep(entry):
    """Tell whether a bundled file is needed."""
    name = entry[0].replace("/", "\\")
    return not any(part.lower() in name.lower() for part in DROP)


a.binaries = [b for b in a.binaries if keep(b)]
a.datas = [d for d in a.datas if keep(d)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Grifo",
    icon=str(ROOT / "packaging" / "grifo.ico"),
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Grifo", upx=False)
