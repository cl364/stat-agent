@echo off
cd /d "%~dp0"
set "PYW=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw"
set "PYTHONIOENCODING=utf-8"
if not exist "work" mkdir "work"
start "" /b "%PYW%" server.py --no-open
exit /b 0