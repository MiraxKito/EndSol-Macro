# EndSol Macro — one-file EXE build

## Important security note

A packaged Python executable cannot be made impossible to decompile. PyInstaller contains Python bytecode and native dependencies that can be extracted. The supplied build makes casual copying harder, but it is not DRM or encryption.

For stronger protection, keep sensitive logic server-side or move the most valuable algorithms to a compiled extension (Cython/Rust/C++), and never embed secrets, cookies, or bot tokens in the executable.

## Build on Windows

1. Open `build_windows_exe.bat` from the project root.
2. The script detects Python and Node.js. If either is missing, it attempts to install it automatically with winget (the Windows App Installer).
3. If winget is unavailable, install/update **App Installer** from the Microsoft Store and rerun the script.
4. Run the script with an internet connection and accept the requested installation permissions.
5. The script reuses a compatible `.venv` or creates one, installs `requirements.txt`, builds `frontend/dist` from the npm lockfile, and runs PyInstaller.
6. The result is `dist\EndSolMacro.exe`.

The build is intentionally one-file (`EXE`, not `COLLECT`). It extracts bundled assets to a temporary PyInstaller directory at runtime.

Release builds use **Python 3.10**. The builder also accepts Python 3.11.


## Included runtime assets

- `frontend/dist/index.html` under the frozen app's `dist` directory
- `biome_tracker/auras_fandom.json`, `biomes_fandom.json`, `items_fandom.json`, `gauntlets_fandom.json`, `achievements_fandom.json`, `npcs_fandom.json`
- `crafting_files_do_not_open/`, when present in the build workspace
- `paths/`
- AutoIt DLLs from `lib/`, packaged at runtime under `autoit/lib/` because PyAutoIt loads them relative to its package directory
- `assets/endsol-macro.ico` as the EXE, native window, taskbar, and panel icon

The Fandom snapshots contain catalog entries and media links. Sol's Book downloads images, audio, and video as users open them and stores them in `%LOCALAPPDATA%\EndSolMacro\media_cache`. The catalog is available on an offline first launch.

## User data locations

The executable must not write beside itself. Runtime data goes to:

- `%LOCALAPPDATA%\EndSolMacro\config.json`
- `%LOCALAPPDATA%\EndSolMacro\logs\macro_logs.txt`
- `%LOCALAPPDATA%\EndSolMacro\logs\error_logs.txt`
- `%LOCALAPPDATA%\EndSolMacro\themes\endsol-theme.json`

Roblox's own logs remain in `%LOCALAPPDATA%\Roblox\logs`.

## Release checks

Test the EXE on a clean Windows user profile:

- first launch and frontend startup;
- config, logs, themes, paths, and crafting files;
- both 1920×1080 / 100% calibration presets, including maximized Windowed mode;
- fullscreen without toggling an already-fullscreen Roblox window;
- fishing and path replay;
- Auto Pop ordering;
- Bloxstrap/single-instance guard;
- import/export and restart persistence.

If one-file startup is too slow or antivirus flags it, ship the equivalent one-folder build instead; it is more reliable for pywebview and native DLLs.

## Running without compiling

For source-mode frontend testing, run `build_frontend.bat` once. It runs `npm ci` only when the locked dependencies are missing, then runs `npm run build`. Later source tests only need `Start.bat`.

The archive is also runnable as source. On Windows, install the dependencies first, build the frontend if `frontend\dist\index.html` is missing, then run:

```bat
.venv\Scripts\activate
python main.py
```

The source mode uses the same AppData folders and the same generated icon. The one-file EXE is only the packaged distribution; it is not required for development or testing.
