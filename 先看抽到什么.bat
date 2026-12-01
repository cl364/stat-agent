@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYEXE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"
set "PYTHONIOENCODING=utf-8"

echo Reading everything in the input folder, no filling. Just a report of what it found.
echo.
"%PYEXE%" -m agent extract %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" echo [OK] Records saved to out folder. Open the records CSV to check.
if not "%RC%"=="0" echo [FAILED] Nothing extracted - see the message above.
echo.
pause
