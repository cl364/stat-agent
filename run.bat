@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

rem Prefer the runtime that already has the dependencies installed.
set "PYEXE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"

set "PYTHONIOENCODING=utf-8"
"%PYEXE%" -m agent %*
