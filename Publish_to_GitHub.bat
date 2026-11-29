@echo off
setlocal EnableExtensions
rem ===================================================================
rem  VU3INI MorseMate - publish to GitHub (public repo VU3INI-MorseMate)
rem  Uses the GitHub CLI (gh) already signed in on this PC.
rem
rem  1. commits all source files (build output, .venv etc. are ignored)
rem  2. creates github.com/<you>/VU3INI-MorseMate if it does not exist, then pushes
rem  3. creates / updates the GitHub Release v<version> with the installer zip
rem     (offers to run Build_Installer.bat first if the zip is not built yet)
rem ===================================================================
title VU3INI MorseMate - Publish to GitHub
cd /d "%~dp0"
set "REPO=VU3INI-MorseMate"
set "DESC=VU3INI MorseMate - offline CW decoder (DeepCW), keyer, waterfall and ADIF logger for IC-7300/MK2, FTDX10 and FT-710. By Sasanka Boruah VU3INI."

rem ---------------------------------------------------------------- tools
where git >nul 2>&1 || (
    echo Git not found - installing with winget...
    winget install --id Git.Git -e --silent --accept-package-agreements --accept-source-agreements
    set "PATH=%PATH%;%ProgramFiles%\Git\cmd"
)
where gh >nul 2>&1 || (
    echo GitHub CLI not found - installing with winget...
    winget install --id GitHub.cli -e --silent --accept-package-agreements --accept-source-agreements
    set "PATH=%PATH%;%ProgramFiles%\GitHub CLI"
)
where git >nul 2>&1 || goto no_tools
where gh >nul 2>&1 || goto no_tools

gh auth status >nul 2>&1
if errorlevel 1 (
    echo You are not signed in to GitHub - a browser window will open.
    gh auth login --web --git-protocol https
    if errorlevel 1 goto fail
)
gh auth setup-git >nul 2>&1
for /f "delims=" %%u in ('gh api user --jq .login') do set "OWNER=%%u"
if not defined OWNER goto fail
for /f "delims=" %%v in ('powershell -NoProfile -Command "(Get-Content version.json -Raw | ConvertFrom-Json).version"') do set "VER=%%v"
if not defined VER goto fail
echo.
echo  Publishing VU3INI MorseMate v%VER% to github.com/%OWNER%/%REPO%
echo  ------------------------------------------------------------

rem ---------------------------------------------------------------- commit
if not exist ".git" (
    git init -b main
    if errorlevel 1 goto fail
)
git config user.name >nul 2>&1 || git config user.name "Sasanka Boruah (VU3INI)"
git config user.email >nul 2>&1 || git config user.email "hamvu3ini@gmail.com"
git add -A
git diff --cached --quiet
if errorlevel 1 (
    git commit -m "VU3INI MorseMate v%VER%"
    if errorlevel 1 goto fail
) else (
    echo  No source changes to commit.
)

rem ---------------------------------------------------------------- repo + push
gh repo view "%OWNER%/%REPO%" >nul 2>&1
if errorlevel 1 (
    echo  Creating public repository %OWNER%/%REPO% ...
    gh repo create "%REPO%" --public --source . --remote origin --description "%DESC%"
    if errorlevel 1 goto fail
)
git remote get-url origin >nul 2>&1 || git remote add origin "https://github.com/%OWNER%/%REPO%.git"
git push -u origin main
if errorlevel 1 goto fail
gh repo edit "%OWNER%/%REPO%" --add-topic ham-radio --add-topic morse-code --add-topic cw --add-topic hamlib --add-topic onnx --add-topic icom --add-topic yaesu >nul 2>&1

rem ---------------------------------------------------------------- release
set "ZIP=dist\VU3INI_MorseMate_v%VER%.zip"
if exist "%ZIP%" goto release
echo.
echo  The installer for v%VER% has not been built yet (%ZIP%).
choice /c YN /m "Build it now (takes 10-30 minutes)"
if errorlevel 2 goto done_no_release
call Build_Installer.bat
if not exist "%ZIP%" goto done_no_release

:release
gh release view "v%VER%" --repo "%OWNER%/%REPO%" >nul 2>&1
if errorlevel 1 (
    gh release create "v%VER%" "%ZIP%" --repo "%OWNER%/%REPO%" --title "VU3INI MorseMate v%VER%" --notes "Windows 10/11 installer. Download VU3INI_MorseMate_v%VER%.zip, extract it and run the Setup .exe. SHA-256 checksums and a file manifest are inside the zip."
) else (
    gh release upload "v%VER%" "%ZIP%" --repo "%OWNER%/%REPO%" --clobber
)
if errorlevel 1 goto fail
echo.
echo  DONE: https://github.com/%OWNER%/%REPO%/releases/tag/v%VER%
start "" "https://github.com/%OWNER%/%REPO%"
pause
exit /b 0

:done_no_release
echo.
echo  Source published: https://github.com/%OWNER%/%REPO%
echo  Run this file again after Build_Installer.bat to attach the installer as a Release.
start "" "https://github.com/%OWNER%/%REPO%"
pause
exit /b 0

:no_tools
echo.
echo  Git or GitHub CLI is missing. Close this window, open a new one and run this file again
echo  (a fresh window picks up newly installed programs).
pause
exit /b 1

:fail
echo.
echo  PUBLISH FAILED - see the messages above.
pause
exit /b 1
