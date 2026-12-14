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

## Signed Windows releases

The desktop application targets Windows 10 and Windows 11 and runs as the current user. For Windows 11 distribution, use a code-signing certificate issued by a CA in the Microsoft Trusted Root Program. Install the Windows SDK Signing Tools and make the certificate and its private key available through the current user's Personal certificate store (`CurrentUser\My`). Keep signing credentials outside the repository. [Microsoft signing requirements](https://learn.microsoft.com/en-us/windows/apps/develop/smart-app-control/code-signing-for-smart-app-control)

In Command Prompt, set the thumbprint, point the builder to SignTool if it is outside `PATH`, and run the signed build:

```bat
set "ENDSOL_SIGNING_THUMBPRINT=YOUR_40_CHARACTER_CERTIFICATE_THUMBPRINT"
set "ENDSOL_SIGNTOOL_PATH=C:\path\to\signtool.exe"
build_windows_exe.bat --signed-release
```

The build preserves valid embedded vendor signatures, signs staged copies of unsigned Windows binaries with SHA-256 and an RFC 3161 timestamp, then signs and verifies the final EXE. A signing error stops the build before it replaces the previous EXE in `dist`. The usual build command produces an unsigned development build.

Before publishing a signed build, verify the expected publisher and test the actual download on a clean Windows 11 machine with Smart App Control enabled. Launch the panel and exercise the native input and OCR dependencies. SmartScreen may still show a reputation warning on a new download. [Microsoft signature testing guidance](https://learn.microsoft.com/en-us/windows/apps/develop/smart-app-control/test-your-app-with-smart-app-control)

## Included runtime assets

- `frontend/dist/index.html` under the frozen app's `dist` directory
- `biome_tracker/auras_fandom.json`, `biomes_fandom.json`, `items_fandom.json`, `gauntlets_fandom.json`, `achievements_fandom.json`, `npcs_fandom.json`
- `paths/`
- AutoIt DLLs from `lib/`, packaged at runtime under `autoit/lib/` because PyAutoIt loads them relative to its package directory
- `assets/endsol-macro.ico` as the EXE, native window, taskbar, and panel icon

The Fandom snapshots contain catalog entries and media links. Sol's Book downloads images, audio, and video as users open them and stores them in `%LOCALAPPDATA%\EndSolMacro\media_cache`. The catalog is available on an offline first launch.

## User data locations

The executable must not write beside itself. Runtime data goes to:

- `%LOCALAPPDATA%\EndSolMacro\config.json`
- `%LOCALAPPDATA%\EndSolMacro\daily_stats.json` and `sim_save.json`
- `%LOCALAPPDATA%\EndSolMacro\Calibrations`, `custom_paths`, `crafting_files_do_not_open` and `profiles`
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
- custom calibrations with **Make Roblox instance on fullscreen** off and on, including a reconnect to the Start screen;
- fishing and path replay;
- Auto Pop ordering;
- Bloxstrap/single-instance guard;
- import/export and restart persistence.

If Windows Security blocks a signed build, check the Code Integrity Operational log for the executable or DLL Windows blocked.

## Running without compiling

For source-mode frontend testing, run `build_frontend.bat` once. It runs `npm ci` only when the locked dependencies are missing, then runs `npm run build`. Later source tests only need `Start.bat`.

The archive is also runnable as source. On Windows, install the dependencies first, build the frontend if `frontend\dist\index.html` is missing, then run:

```bat
.venv\Scripts\activate
python main.py
```

The source mode uses the same AppData folders and the same generated icon. EndSol does not download the panel if the local build is missing. Build it again with `build_frontend.bat`. For local Vite development only, use `ENDSOL_DEV_FRONTEND=1` and start Vite on `127.0.0.1:5173`. The one-file EXE is only the packaged distribution; it is not required for development or testing.
