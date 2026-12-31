# -*- mode: python ; coding: utf-8 -*-
"""Optimized PyInstaller specification for TxtPress desktop application."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH)
WASAPI_DIR = ROOT / "native" / "wasapi_capture" / "bin" / "release_out"

# Bundle native WASAPI Process Loopback / System Loopback helper
datas = []
for name in (
    "wasapi_capture.exe",
    "wasapi_capture.dll",
    "wasapi_capture.deps.json",
    "wasapi_capture.runtimeconfig.json",
):
    p = WASAPI_DIR / name
    if p.exists():
        datas.append((str(p), "bin"))

# Include faster-whisper Silero VAD ONNX model assets
datas += collect_data_files("faster_whisper")

# Include CTranslate2, ONNX Runtime, and PortAudio native binaries
binaries = []
binaries += collect_dynamic_libs("ctranslate2")
binaries += collect_dynamic_libs("onnxruntime")

hiddenimports = [
    "ctranslate2",
    "faster_whisper",
    "onnxruntime",
    "av",
    "sounddevice",
    "_sounddevice_data",
    "psutil",
    "PySide6.QtMultimedia",
]

excludes = [
    # Unused heavy Qt modules (saves >200 MB)
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebChannel",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick3D",
    "PySide6.QtQml",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtWebSockets",
    "PySide6.QtNetworkAuth",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtTextToSpeech",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPrintSupport",
    "PySide6.QtMultimediaWidgets",
    # Unused dev / stdlib modules
    "tkinter",
    "pytest",
    "py",
    "unittest",
    "pydoc",
    "doctest",
    "pdb",
    "matplotlib",
    "scipy",
    "torch",
    "PIL",
    "setuptools",
    "pip",
    "wheel",
    "distutils",
    "ensurepip",
    "idlelib",
    "lib2to3",
    "turtledemo",
]

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=2,
)

# Strip unused Qt DLLs, software OpenGL, and locale bloat from binaries/datas
_DROP_BINARY_PREFIXES = (
    "qt6webengine",
    "qt6pdf",
    "qt6quick",
    "qt6qml",
    "qt63d",
    "qt6designer",
    "qt6charts",
    "qt6datavisualization",
    "qt6graphs",
    "qt6shadertools",
    "qt6virtualkeyboard",
    "qt6spatialaudio",
    "qt6texttospeech",
    "qt6bluetooth",
    "qt6nfc",
    "qt6positioning",
    "qt6location",
    "qt6sensors",
    "qt6serialport",
    "qt6websockets",
    "qt6remoteobjects",
    "qt6scxml",
    "qt6statemachine",
    "qt6svg",
    "qt6opengl",
    "qt6printsupport",
    "qt6multimediawidgets",
    "opengl32sw.dll",
    "d3dcompiler_47.dll",
    "qdirect2d.dll",
    "qminimal.dll",
    "qoffscreen.dll",
)

_DROP_PLUGIN_DIRS = (
    "/plugins/imageformats/",
    "/plugins/tls/",
    "/plugins/networkinformation/",
    "/plugins/generic/",
    "/plugins/iconengines/",
)

def _keep_binary(entry):
    rel = entry[0].replace("\\", "/").lower()
    name = Path(entry[0]).name.lower()
    if any(name.startswith(p) for p in _DROP_BINARY_PREFIXES):
        return False
    if any(d in rel for d in _DROP_PLUGIN_DIRS):
        return False
    return True

def _keep_data(entry):
    rel = entry[0].replace("\\", "/").lower()
    if "/translations/" in rel and not (rel.endswith("_en.qm") or rel.endswith("_th.qm")):
        return False
    if "qtwebengine" in rel or "/qml/" in rel:
        return False
    return True

a.binaries = [b for b in a.binaries if _keep_binary(b)]
a.datas = [d for d in a.datas if _keep_data(d)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TxtPress",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="TxtPress",
)
