@echo off
setlocal EnableExtensions
cd /d "%~dp0" || exit /b 1
if not exist "frontend\dist\index.html" (
  echo [ERROR] Build the panel with build_frontend.bat first.
  if /i not "%~1"=="--check" pause
  exit /b 1
)
set "PY="
set "PY_ARGS="
if exist ".venv\Scripts\pythonw.exe" (
  set "PY=%~dp0.venv\Scripts\pythonw.exe"
  goto :ready
)
if exist "%LOCALAPPDATA%\Programs\Python\Python310\pythonw.exe" (
  set "PY=%LOCALAPPDATA%\Programs\Python\Python310\pythonw.exe"
  goto :ready
)
where pyw.exe >nul 2>nul && (
  set "PY=pyw.exe"
  set "PY_ARGS=-3.10"
  goto :ready
)
for /f "delims=" %%P in ('where pythonw.exe 2^>nul') do if not defined PY set "PY=%%P"
if defined PY goto :ready
echo [ERROR] No Python windowed interpreter found. Install Python and the project requirements.
if /i not "%~1"=="--check" pause
exit /b 1

:ready
if /i "%~1"=="--check" (
  echo Panel found. Source launcher: "%PY%" %PY_ARGS%
  exit /b 0
)
start "" "%PY%" %PY_ARGS% "%~dp0main.py"
exit /b %errorlevel%
