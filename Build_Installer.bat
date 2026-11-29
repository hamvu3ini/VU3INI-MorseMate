@echo off
setlocal EnableExtensions
rem ===================================================================
rem  VU3INI MorseMate - build the Windows installer
rem  Output: dist\VU3INI_MorseMate_v<version>.zip  (contains the Setup .exe)
rem
rem  Build_Installer.bat           GPU (NVIDIA CUDA) installer
rem  Build_Installer.bat cpu       smaller CPU-only installer
rem  Build_Installer.bat patch     bump version 1.0.0 -> 1.0.1, then build (also: minor, major)
rem ===================================================================
title VU3INI MorseMate - Build Installer
cd /d "%~dp0"

set "PY="
py -3.12 -c "import sys" >nul 2>&1 && set "PY=py -3.12"
if not defined PY py -3.13 -c "import sys" >nul 2>&1 && set "PY=py -3.13"
if not defined PY py -3.11 -c "import sys" >nul 2>&1 && set "PY=py -3.11"
if not defined PY python -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY (
    echo Python 3.11-3.13 is required. Run Run_MorseMate.bat once, or install Python 3.12 from python.org.
    pause
    exit /b 1
)

set "ARGS="
if /i "%~1"=="cpu" set "ARGS=--flavor cpu"
if /i "%~1"=="patch" set "ARGS=--bump patch"
if /i "%~1"=="minor" set "ARGS=--bump minor"
if /i "%~1"=="major" set "ARGS=--bump major"

echo Building with %PY% build_release.py %ARGS%
echo (first build needs internet and takes 10-30 minutes)
echo.
%PY% build_release.py %ARGS%
if errorlevel 1 (
    echo.
    echo BUILD FAILED - see the messages above.
    pause
    exit /b 1
)
echo.
echo Done. Opening the dist folder...
start "" "%~dp0dist"
pause
