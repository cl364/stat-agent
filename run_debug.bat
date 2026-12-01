@echo off
cd /d "%~dp0"
set "PYEXE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"
set "PYTHONIOENCODING=utf-8"
if not exist "work" mkdir "work"
"%PYEXE%" server.py --no-open >> "work\server.log" 2>&1
