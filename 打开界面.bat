@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYEXE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"
set "PYTHONIOENCODING=utf-8"

echo Starting stat-agent UI...
echo The browser will open automatically. Close this window to stop.
echo.
"%PYEXE%" server.py %*
pause
