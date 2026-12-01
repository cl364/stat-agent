@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo  Push "stat-agent" to GitHub
echo.
echo  STEP 1 (do this first, in a browser):
echo    https://github.com/new
echo    name: stat-agent   visibility: Public
echo    Do NOT tick README / .gitignore / license
echo.
echo  STEP 2: paste the repo URL below, like
echo    https://github.com/your-name/stat-agent.git
echo ============================================================
echo.

set /p REPO=Repo URL: 
if "%REPO%"=="" (
  echo No URL given, nothing to do.
  pause
  exit /b 1
)

git remote remove origin >nul 2>&1
git remote add origin "%REPO%"
git branch -M main

echo.
echo Pushing... If a browser window pops up, sign in to GitHub and allow access.
echo.
git push -u origin main

if errorlevel 1 (
  echo.
  echo [FAILED]
  echo   - check the URL is correct and the repo exists
  echo   - the repo must be EMPTY (no README created on the website)
  echo   - if login failed, run again and complete the browser sign-in
) else (
  echo.
  echo [OK] Code is on GitHub.
  echo.
  echo Next: repo - Settings - Pages
  echo       Source: Deploy from a branch
  echo       Branch: main     Folder: /docs     then Save
  echo       Wait 1-2 minutes, then open:
  echo       https://YOUR-NAME.github.io/stat-agent/
)
echo.
pause
