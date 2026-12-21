# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: one-file, windowed LocalKit (dist/LocalKit.exe)."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve()
ASSETS = ROOT / "src" / "project_hub" / "assets"

# Unused Qt modules and networking clients are excluded. The stdlib HTTPS client is
# kept only for BIT's opt-in voice/brain downloader (project_hub/core/jexter_downloads.py).
# urllib.parse stays too: pathlib and email.utils need it without opening sockets.
EXCLUDES = [
    "socketserver", "selectors",
    "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "xmlrpc",
    "webbrowser", "asyncio", "wsgiref",
    "PySide6.QtNetwork", "PySide6.QtNetworkAuth", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.QtQuickWidgets", "PySide6.QtQuick3D", "PySide6.QtQuickControls2", "PySide6.QtSql",
    "PySide6.QtSvg", "PySide6.QtSvgWidgets", "PySide6.QtTest", "PySide6.QtXml",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtPrintSupport", "PySide6.QtDBus",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtWebView", "PySide6.QtHttpServer",
    "PySide6.QtRemoteObjects", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput", "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras", "PySide6.Qt3DAnimation", "PySide6.QtConcurrent", "PySide6.QtUiTools",
    "PySide6.QtStateMachine", "PySide6.QtScxml", "PySide6.QtSensors", "PySide6.QtSerialPort",
    "PySide6.QtSerialBus", "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtLocation", "PySide6.QtTextToSpeech", "PySide6.QtSpatialAudio", "PySide6.QtPdf",
    "PySide6.QtPdfWidgets", "PySide6.QtOpcUa", "PySide6.QtMqtt", "PySide6.QtCoap",
    "PySide6.QtGrpc", "PySide6.QtProtobuf", "PySide6.QtAsyncio", "PySide6.QtAxContainer",
    # Unused toolkits / dev packages that might exist in the build environment
    "tkinter", "PIL", "unittest", "pydoc", "doctest", "test", "lib2to3", "pip", "setuptools",
    "pkg_resources", "wheel",
]

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[(str(ASSETS), "project_hub/assets")],
    hiddenimports=collect_submodules("pypdf"),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

# PySide6's hook collects every installed Qt DLL, plugin, and translation. Keep only
# what QtCore/QtGui/QtWidgets actually load so unused Qt code (Network, QML, WebEngine,
# Pdf, Svg, OpenGL...) is not shipped. shiboken6 lives in its own folder and is kept.
_KEEP_QT_BINARIES = {
    "PySide6/Qt6Core.dll",
    "PySide6/Qt6Gui.dll",
    "PySide6/Qt6Widgets.dll",
    "PySide6/QtCore.pyd",
    "PySide6/QtGui.pyd",
    "PySide6/QtWidgets.pyd",
    "PySide6/pyside6.abi3.dll",
    "PySide6/MSVCP140.dll",
    "PySide6/MSVCP140_1.dll",
    "PySide6/MSVCP140_2.dll",
    "PySide6/VCRUNTIME140.dll",
    "PySide6/VCRUNTIME140_1.dll",
    "PySide6/plugins/platforms/qwindows.dll",
    "PySide6/plugins/styles/qmodernwindowsstyle.dll",
    "PySide6/plugins/imageformats/qico.dll",
    "PySide6/plugins/imageformats/qjpeg.dll",
    "PySide6/plugins/imageformats/qwebp.dll",
    "PySide6/plugins/imageformats/qtiff.dll",
    "PySide6/plugins/imageformats/qgif.dll",
}


def _normalized(entry):
    return entry[0].replace("\\", "/")


a.binaries = [
    entry for entry in a.binaries
    if not _normalized(entry).lower().startswith("pyside6/") or _normalized(entry) in _KEEP_QT_BINARIES
]
a.datas = [entry for entry in a.datas if not _normalized(entry).lower().startswith("pyside6/")]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="LocalKit",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ASSETS / "app.ico"),
)
