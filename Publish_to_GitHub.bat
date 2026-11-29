@echo off
setlocal EnableExtensions
rem ===================================================================
rem  VU3INI MorseMate - publish to GitHub  (github.com/<you>/VU3INI-MorseMate)
rem  Uses Git + the GitHub CLI (gh) signed in on this PC.
rem   1. commits the source (build output, .venv etc. are ignored)
rem   2. pushes to GitHub - works whether this folder is a git clone or a plain unzipped copy
rem   3. creates / updates the GitHub Release v<version> with dist\VU3INI_MorseMate_v<version>.zip
rem  Everything is also written to Publish_log.txt
rem ===================================================================
title VU3INI MorseMate - Publish to GitHub
cd /d "%~dp0"
set "REPO=VU3INI-MorseMate"
set "LOG=%~dp0Publish_log.txt"
echo ==== Publish started %DATE% %TIME% ==== > "%LOG%"

rem ---------------------------------------------------------------- tools (no PATH edits inside ( ) blocks)
where git >nul 2>&1
if not errorlevel 1 goto have_git
if exist "%ProgramFiles%\Git\cmd\git.exe" goto add_git
echo Installing Git with winget...
winget install --id Git.Git -e --silent --accept-package-agreements --accept-source-agreements
:add_git
set "PATH=%PATH%;%ProgramFiles%\Git\cmd"
:have_git
where gh >nul 2>&1
if not errorlevel 1 goto have_gh
if exist "%ProgramFiles%\GitHub CLI\gh.exe" goto add_gh
echo Installing GitHub CLI with winget...
winget install --id GitHub.cli -e --silent --accept-package-agreements --accept-source-agreements
:add_gh
set "PATH=%PATH%;%ProgramFiles%\GitHub CLI"
:have_gh
where git >nul 2>&1
if errorlevel 1 goto no_tools
where gh >nul 2>&1
if errorlevel 1 goto no_tools

gh auth status >> "%LOG%" 2>&1
if not errorlevel 1 goto signed_in
echo You are not signed in to GitHub - a browser window will open.
gh auth login --web --git-protocol https
if errorlevel 1 goto fail
:signed_in
gh auth setup-git >> "%LOG%" 2>&1

set "OWNER="
for /f "delims=" %%u in ('gh api user --jq .login') do set "OWNER=%%u"
if not defined OWNER goto fail_owner
set "VER="
for /f "delims=" %%v in ('powershell -NoProfile -Command "(Get-Content -Raw version.json | ConvertFrom-Json).version"') do set "VER=%%v"
if not defined VER goto fail_version
set "URL=https://github.com/%OWNER%/%REPO%.git"
echo.
echo  Publishing VU3INI MorseMate v%VER% to github.com/%OWNER%/%REPO%
echo  ------------------------------------------------------------
echo Owner %OWNER%  version %VER% >> "%LOG%"

rem ---------------------------------------------------------------- repository on GitHub
gh repo view "%OWNER%/%REPO%" >> "%LOG%" 2>&1
if not errorlevel 1 goto repo_exists
echo  Creating public repository %OWNER%/%REPO% ...
gh repo create "%OWNER%/%REPO%" --public --description "VU3INI MorseMate - offline CW decoder, keyer, waterfall and ADIF logger by Sasanka Boruah VU3INI" >> "%LOG%" 2>&1
if errorlevel 1 goto fail
:repo_exists

rem ---------------------------------------------------------------- local git
if exist ".git" goto have_repo
echo  Linking this folder to the GitHub repository...
git init -b main >> "%LOG%" 2>&1
if errorlevel 1 goto fail
:have_repo
git config user.name >nul 2>&1
if errorlevel 1 git config user.name "Sasanka Boruah (VU3INI)"
git config user.email >nul 2>&1
if errorlevel 1 git config user.email "hamvu3ini@gmail.com"
git config core.autocrlf false
git remote get-url origin >nul 2>&1
if errorlevel 1 git remote add origin "%URL%"
git remote set-url origin "%URL%"

rem If GitHub already has commits that this folder doesn't know about (plain unzipped copy),
rem adopt them as history without touching the files here.
git fetch origin main >> "%LOG%" 2>&1
if errorlevel 1 goto no_remote_history
git rev-parse --verify -q HEAD >nul 2>&1
if not errorlevel 1 goto have_history
echo  Using the existing GitHub history...
git reset --soft origin/main >> "%LOG%" 2>&1
goto have_history
:no_remote_history
echo  (GitHub repository is empty - first upload)
:have_history
git branch -M main >> "%LOG%" 2>&1

rem ---------------------------------------------------------------- commit + push
git add -A >> "%LOG%" 2>&1
git diff --cached --quiet
if not errorlevel 1 goto nothing_to_commit
git commit -m "VU3INI MorseMate v%VER%" >> "%LOG%" 2>&1
if errorlevel 1 goto fail
echo  Committed v%VER%.
goto push
:nothing_to_commit
echo  No source changes to commit.
:push
echo  Pushing to GitHub...
git push -u origin main >> "%LOG%" 2>&1
if not errorlevel 1 goto pushed
echo  GitHub has newer commits - merging them first...
git pull --no-rebase --no-edit -X ours origin main >> "%LOG%" 2>&1
if errorlevel 1 goto fail
git push -u origin main >> "%LOG%" 2>&1
if errorlevel 1 goto fail
:pushed
echo  Source published.
gh repo edit "%OWNER%/%REPO%" --add-topic ham-radio --add-topic morse-code --add-topic cw --add-topic hamlib >> "%LOG%" 2>&1

rem ---------------------------------------------------------------- release with installer
set "ZIP=dist\VU3INI_MorseMate_v%VER%.zip"
if exist "%ZIP%" goto release
echo.
echo  The installer for v%VER% is not built yet - %ZIP%
choice /c YN /m "Build it now? It takes 10-30 minutes"
if errorlevel 2 goto done_no_release
call "%~dp0Build_Installer.bat"
if not exist "%ZIP%" goto done_no_release
:release
gh release view "v%VER%" --repo "%OWNER%/%REPO%" >> "%LOG%" 2>&1
if errorlevel 1 goto release_create
gh release upload "v%VER%" "%ZIP%" --repo "%OWNER%/%REPO%" --clobber >> "%LOG%" 2>&1
if errorlevel 1 goto fail
goto released
:release_create
gh release create "v%VER%" "%ZIP%" --repo "%OWNER%/%REPO%" --target main --title "VU3INI MorseMate v%VER%" --notes "Windows 10/11 installer: download VU3INI_MorseMate_v%VER%.zip, extract it and run the Setup program. Already have MorseMate 1.1 or newer? Click Updates inside the program." >> "%LOG%" 2>&1
if errorlevel 1 goto fail
:released
echo.
echo  DONE: https://github.com/%OWNER%/%REPO%/releases/tag/v%VER%
start "" "https://github.com/%OWNER%/%REPO%/releases"
pause
exit /b 0

:done_no_release
echo.
echo  Source published: https://github.com/%OWNER%/%REPO%
echo  Run Build_Installer.bat and then this file again to attach the installer as a Release.
start "" "https://github.com/%OWNER%/%REPO%"
pause
exit /b 0

:no_tools
echo.
echo  Git or the GitHub CLI was just installed. Close this window and run this file again.
pause
exit /b 1

:fail_owner
echo.
echo  Could not read your GitHub user name. Run:  gh auth login   then try again.
pause
exit /b 1

:fail_version
echo.
echo  Could not read version.json in %~dp0
pause
exit /b 1

:fail
echo.
echo  PUBLISH FAILED. The last lines of Publish_log.txt:
echo  --------------------------------------------------
powershell -NoProfile -Command "Get-Content -Tail 15 '%LOG%'"
echo.
echo  Send me Publish_log.txt if you can't see what went wrong.
pause
exit /b 1
