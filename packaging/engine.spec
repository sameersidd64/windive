# PyInstaller: the engine as one folder, shipped inside the app.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

root = Path(SPECPATH).parent
datas, binaries, hidden = [(str(root / "vendor"), "vendor")], [], []
for package in ("onnx_asr", "sounddevice", "_sounddevice_data"):
    d, b, h = collect_all(package)
    datas, binaries, hidden = datas + d, binaries + b, hidden + h
# The engine checks that these are installed before it offers on-device speech.
for package in ("onnx-asr", "onnxruntime", "numpy"):
    datas += copy_metadata(package)
# UI Automation's generated wrapper: made on the build machine, not on the user's.
import comtypes.client

comtypes.client.GetModule("UIAutomationCore.dll")
hidden += collect_submodules("comtypes.gen") + ["comtypes.stream", "win32cred", "win32clipboard", "win32api"]

# A personal add-on (local/windive_local.py) goes into builds for this PC only:
# set WINDIVE_LOCAL=1. Published builds never contain it.
import os

addon = [str(root / "local")] if os.environ.get("WINDIVE_LOCAL") == "1" else []
if addon:
    hidden += ["windive_local"]
    d, b, h = collect_all("faster_whisper")
    datas, binaries, hidden = datas + d, binaries + b, hidden + h

a = Analysis(
    [str(root / "packaging" / "engine_main.py")],
    pathex=[str(root), str(root / "vendor"), *addon],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden + collect_submodules("freefall", filter=lambda n: not n.startswith(("freefall.mcp", "freefall.bench"))),
    excludes=([] if addon else ["windive_local", "faster_whisper", "ctranslate2", "av", "tokenizers", "huggingface_hub"]) + ["PySide6", "shiboken6", "tkinter", "pytest", "sympy", "mpmath", "AppKit", "Quartz"],
)
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="windive-engine", console=True, icon=str(root / "ui" / "assets" / "icon.ico"))
COLLECT(exe, a.binaries, a.datas, name="windive-engine")
