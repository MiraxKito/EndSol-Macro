# PyInstaller one-file build for EndSol Macro.
# Build on Windows with: python -m PyInstaller --clean --noconfirm EndSolMacro.spec
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from PyInstaller.config import CONF
from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH)
frontend_dist = ROOT / "frontend" / "dist"

hiddenimports = [
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
    "webview.platforms.cef",
    "win32api", "win32con", "win32gui", "win32process", "win32clipboard",
    "pythoncom", "pywintypes",
    "PIL._imaging", "cv2", "mss", "autoit", "keyboard", "mouse",
    "winocr", "ttkbootstrap", "discord", "numpy",
]
hiddenimports += collect_submodules("webview")

datas = [
    (str(frontend_dist), "dist"),
    (str(ROOT / "biome_tracker" / "biomes_fandom.json"), "biome_tracker"),
    (str(ROOT / "biome_tracker" / "auras_fandom.json"), "biome_tracker"),
    (str(ROOT / "biome_tracker" / "items_fandom.json"), "biome_tracker"),
    (str(ROOT / "biome_tracker" / "gauntlets_fandom.json"), "biome_tracker"),
    (str(ROOT / "biome_tracker" / "achievements_fandom.json"), "biome_tracker"),
    (str(ROOT / "biome_tracker" / "npcs_fandom.json"), "biome_tracker"),
    (str(ROOT / "paths"), "paths"),
    (str(ROOT / "assets" / "biome_icons"), "assets/biome_icons"),
    (str(ROOT / "assets" / "endsol-macro.ico"), "assets"),
]
binaries = [
    # PyAutoIt loads DLLs relative to autoit/__file__ + autoit/lib.
    # They must therefore be collected under autoit/lib, not project lib.
    (str(ROOT / "lib" / "AutoItX3.dll"), "autoit/lib"),
    (str(ROOT / "lib" / "AutoItX3_x64.dll"), "autoit/lib"),
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter.test", "ports.linux", "ports.android"],
    noarchive=False,
)
# OpenCV's hook also picks up FFmpeg DLLs left by other OpenCV wheels.
opencv_files = {file.name.lower() for file in distribution("opencv-python-headless").files or ()}
a.binaries = [
    (name, source, kind) for name, source, kind in a.binaries
    if not Path(name).name.lower().startswith("opencv_videoio_ffmpeg")
    or Path(name).name.lower() in opencv_files
]

if os.environ.get("ENDSOL_SIGN_RELEASE") == "1":
    # Sign copies so the build never changes installed or checked-in DLLs.
    staging = Path(CONF["workpath"]) / "signing"
    bundled_files = {}

    def stage_binaries(entries):
        staged_entries = []
        for name, source, kind in entries:
            if Path(name).suffix.lower() in {".exe", ".dll", ".pyd", ".ocx"}:
                if source not in bundled_files:
                    target = staging / str(len(bundled_files)) / Path(source).name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
                    bundled_files[source] = str(target)
                source = bundled_files[source]
            staged_entries.append((name, source, kind))
        return staged_entries

    a.binaries = stage_binaries(a.binaries)
    a.datas = stage_binaries(a.datas)
    file_list = staging / "files.json"
    file_list.write_text(json.dumps(list(bundled_files.values())), encoding="utf-8")
    subprocess.run([
        sys.executable, str(ROOT / "sign_windows_artifacts.py"), "--file-list", str(file_list),
    ], check=True)

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="EndSolMacro",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ROOT / "assets" / "endsol-macro.ico"),
)
