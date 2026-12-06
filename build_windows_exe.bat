@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title EndSol Macro - Windows EXE Builder

set "ENDSOL_SIGN_RELEASE="
set "NO_PAUSE="
:parse_args
if "%~1"=="" goto :args_done
if /i "%~1"=="--no-pause" (
  set "NO_PAUSE=1"
) else if /i "%~1"=="--signed-release" (
  set "ENDSOL_SIGN_RELEASE=1"
) else (
  echo Usage: build_windows_exe.bat [--signed-release] [--no-pause]
  exit /b 1
)
shift
goto :parse_args
:args_done
set "PY_EXE="
set "PY_ARGS="
set "VENV_PY=.venv\Scripts\python.exe"
set "BUILD_STEP=Detecting Python"

REM Use a Python version covered by the release build.
echo [1/6] Detecting Python 3.10 or 3.11...
if exist "%LocalAppData%\Programs\Python\Python310\python.exe" (
  set "PY_EXE=%LocalAppData%\Programs\Python\Python310\python.exe"
  goto :found_python
)
py -3.10 --version >nul 2>nul
if not errorlevel 1 (
  set "PY_EXE=py"
  set "PY_ARGS=-3.10"
  goto :found_python
)
if exist "%LocalAppData%\Programs\Python\Python311\python.exe" (
  set "PY_EXE=%LocalAppData%\Programs\Python\Python311\python.exe"
  goto :found_python
)
py -3.11 --version >nul 2>nul
if not errorlevel 1 (
  set "PY_EXE=py"
  set "PY_ARGS=-3.11"
  goto :found_python
)
python -c "import sys; sys.exit(sys.version_info[:2] not in ((3, 10), (3, 11)))" >nul 2>nul
if not errorlevel 1 (
  set "PY_EXE=python"
  goto :found_python
)

if not defined PY_EXE (
  echo Python was not found. Trying automatic installation with winget...
  winget --version >nul 2>nul
  if errorlevel 1 goto :fail_no_installer
  winget install --id Python.Python.3.10 --exact --scope user --accept-source-agreements --accept-package-agreements
  if errorlevel 1 goto :fail
  set "PATH=%LocalAppData%\Programs\Python\Python310;%LocalAppData%\Programs\Python\Python310\Scripts;%PATH%"
  py -3.10 --version >nul 2>nul
  if not errorlevel 1 (
    set "PY_EXE=py"
    set "PY_ARGS=-3.10"
  ) else if exist "%LocalAppData%\Programs\Python\Python310\python.exe" (
    set "PY_EXE=%LocalAppData%\Programs\Python\Python310\python.exe"
  )
)
if not defined PY_EXE goto :fail_python

:found_python
echo Using "%PY_EXE%" %PY_ARGS%
if defined ENDSOL_SIGN_RELEASE (
  set "BUILD_STEP=Checking Windows release signing configuration"
  "%PY_EXE%" %PY_ARGS% "%~dp0sign_windows_artifacts.py" --check
  if errorlevel 1 goto :fail
)
set "BUILD_STEP=Preparing Python virtual environment"
echo [2/6] %BUILD_STEP%...
if exist "%VENV_PY%" (
  "%VENV_PY%" -c "import sys; sys.exit(sys.version_info[:2] not in ((3, 10), (3, 11)))" >nul 2>nul
  if not errorlevel 1 goto :install_python
)
"%PY_EXE%" %PY_ARGS% -m venv --clear .venv
if errorlevel 1 goto :fail

:install_python
set "BUILD_STEP=Installing Python dependencies"
echo [3/6] %BUILD_STEP%...
"%VENV_PY%" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :fail

set "BUILD_STEP=Checking Node.js and npm"
echo [4/6] %BUILD_STEP%...
where npm >nul 2>nul
if errorlevel 1 (
  echo Node.js was not found. Trying automatic installation with winget...
  winget --version >nul 2>nul
  if errorlevel 1 goto :fail_no_installer
  winget install --id OpenJS.NodeJS.LTS --exact --scope user --accept-source-agreements --accept-package-agreements
  if errorlevel 1 goto :fail
  set "PATH=%ProgramFiles%\nodejs;%LocalAppData%\Programs\nodejs;%PATH%"
)
where npm >nul 2>nul
if errorlevel 1 goto :fail_node
set "BUILD_STEP=Installing frontend dependencies"
echo [5/6] %BUILD_STEP%...
call npm --prefix frontend ci --no-audit --no-fund
if errorlevel 1 goto :fail
set "BUILD_STEP=Building frontend"
call npm --prefix frontend run build
if errorlevel 1 goto :fail

set "BUILD_STEP=Building one-file EXE with PyInstaller"
echo [6/6] %BUILD_STEP%...
if not exist assets\endsol-macro.ico goto :fail_icon
"%VENV_PY%" -m PyInstaller --noconfirm --clean --distpath "build\output" EndSolMacro.spec
if errorlevel 1 goto :fail
if not exist "build\output\EndSolMacro.exe" goto :fail_no_exe
if defined ENDSOL_SIGN_RELEASE (
  set "BUILD_STEP=Signing and verifying EndSolMacro.exe"
  "%VENV_PY%" "%~dp0sign_windows_artifacts.py" --file "%~dp0build\output\EndSolMacro.exe"
  if errorlevel 1 goto :fail
)
set "BUILD_STEP=Moving EndSolMacro.exe to dist"
if not exist "dist\" mkdir "dist"
move /y "build\output\EndSolMacro.exe" "dist\EndSolMacro.exe" >nul
if errorlevel 1 goto :fail

rem The build carries the release tag it belongs to. Without it the update
rem check compares the newest release tag with the macro version, they never
rem match for a fix release and the panel keeps offering an update to the
rem build that IS the update.
echo.
echo Build info:
findstr /C:"current_version =" main.py
findstr /C:"current_release_tag =" main.py
echo   Publish this EXE under exactly that release tag.
echo.

echo.
echo SUCCESS: dist\EndSolMacro.exe
if not defined ENDSOL_SIGN_RELEASE echo Unsigned build. Use --signed-release for a signed distribution.
if not defined NO_PAUSE pause
endlocal
exit /b 0

:fail_no_installer
echo ERROR: Python/Node.js is missing and winget is unavailable. Install App Installer from Microsoft Store, then rerun.
goto :pause_fail
:fail_python
echo ERROR: Python 3.10/3.11 was not found. Install Python 3.10 from https://www.python.org/downloads/
goto :pause_fail
:fail_node
echo ERROR: Node.js installation completed but npm was not detected. Restart this script or Windows and retry.
goto :pause_fail
:fail_icon
echo ERROR: assets\endsol-macro.ico is missing.
goto :pause_fail
:fail_no_exe
echo ERROR: PyInstaller finished but EndSolMacro.exe was not created.
goto :pause_fail
:fail
echo.
echo ERROR: %BUILD_STEP% failed. Read the error above.
goto :pause_fail
:pause_fail
if not defined NO_PAUSE pause
endlocal
exit /b 1
