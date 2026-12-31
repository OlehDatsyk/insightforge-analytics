@echo off
setlocal
title InsightForge AI
cd /d "%~dp0"

rem The Python launcher finds the newest version; "python" is used if it is missing.
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

%PY% scripts\start.py
if errorlevel 1 goto failed
goto end

:nopython
echo Python 3.12 or newer is not installed. Get it from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" in the installer. Then start this file again.
:failed
echo.
if not defined NO_PAUSE pause
exit /b 1
:end
