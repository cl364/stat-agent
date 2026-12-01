@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYEXE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"
set "PYTHONIOENCODING=utf-8"
if not exist "work" mkdir "work"

title stat-agent - keep this window open
echo Starting stat-agent ... http://127.0.0.1:8777/
echo Keep this window open while you work.
echo.

:loop
"%PYEXE%" server.py
echo.
echo [server exited] restarting in 3 seconds ... Ctrl+C to quit.
ping -n 4 127.0.0.1 >nul
goto loop