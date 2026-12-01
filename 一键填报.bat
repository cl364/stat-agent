@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYEXE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"
set "PYTHONIOENCODING=utf-8"

"%PYEXE%" -m agent fill --outdir out %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" echo [OK] Done. Check the out folder.
if not "%RC%"=="0" echo [FAILED] Read the message above.
echo.
pause
