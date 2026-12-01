@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo  Push "stat-agent" to GitHub
echo.
echo  STEP 1 - do this first in a browser:
echo    https://github.com/new
echo    name: stat-agent    visibility: Public
echo    do NOT tick README / .gitignore / license
echo.
echo  STEP 2 - paste the repo URL below, example:
echo    https://github.com/your-name/stat-agent.git
echo ============================================================
echo.

set /p REPO=Repo URL: 
if "%REPO%"=="" goto :nocurl

git remote remove origin >nul 2>&1
git remote add origin "%REPO%"
git branch -M main

echo.
echo Pushing... if a browser window pops up, sign in and allow access.
echo.
git push -u origin main
if errorlevel 1 goto :retry
goto :done

:retry
echo.
echo [WARN] Push was rejected - the branch probably already exists on the remote.
echo        Syncing with remote and trying again...
git pull --rebase origin main
if errorlevel 1 goto :fail
git push -u origin main
if errorlevel 1 goto :fail
goto :done

:done
echo.
echo [OK] Code is on GitHub.
echo.
echo Next - repo Settings - Pages
echo   Source: Deploy from a branch
echo   Branch: main     Folder: /docs     then Save
echo   Wait 1-3 minutes, then open:
echo   https://YOUR-NAME.github.io/stat-agent/
goto :end

:fail
echo.
echo [FAILED] Still not pushed. Check:
echo   - the URL is spelled correctly and the repo exists
echo   - you completed the browser sign-in
echo   - the repo is Public
goto :end

:nocurl
echo No URL given, nothing to do.

:end
echo.
pause
