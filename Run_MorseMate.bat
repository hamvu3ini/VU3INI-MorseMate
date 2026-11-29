@echo off
setlocal EnableExtensions
rem ===================================================================
rem  VU3INI MorseMate - one-click launcher
rem  Created by Sasanka Boruah (VU3INI)
rem
rem  First run : finds/installs Python 3.12, creates a private .venv,
rem              installs the GPU build if an NVIDIA card is present
rem              (CPU build otherwise), then starts MorseMate.
rem  Later runs: starts MorseMate immediately.
rem
rem  Options   : Run_MorseMate.bat debug    (keep console open, show errors)
rem              Run_MorseMate.bat cpu      (force CPU-only packages)
rem              Run_MorseMate.bat reset    (delete .venv and set up again)
rem ===================================================================
title VU3INI MorseMate
cd /d "%~dp0"
set "APPDIR=%~dp0"
set "VENV=%APPDIR%.venv"
set "MARKER=%VENV%\morsemate_ready.txt"
set "MODE=%~1"

if /i "%MODE%"=="reset" (
    echo Removing old environment...
    rmdir /s /q "%VENV%" 2>nul
    set "MODE="
)

if exist "%MARKER%" goto check_packages

rem ---------------------------------------------------------------- find Python
echo.
echo  VU3INI MorseMate - first-time setup
echo  -----------------------------------
set "PY="
py -3.12 -c "import sys" >nul 2>&1 && set "PY=py -3.12"
if not defined PY py -3.13 -c "import sys" >nul 2>&1 && set "PY=py -3.13"
if not defined PY py -3.11 -c "import sys" >nul 2>&1 && set "PY=py -3.11"
if not defined PY python -c "import sys; sys.exit(0 if (3,11)<=sys.version_info[:2]<=(3,13) else 1)" >nul 2>&1 && set "PY=python"
if defined PY goto have_python

echo  Python 3.11-3.13 not found. Installing Python 3.12 with winget...
winget install --id Python.Python.3.12 -e --silent --accept-package-agreements --accept-source-agreements
py -3.12 -c "import sys" >nul 2>&1 && set "PY=py -3.12"
if defined PY goto have_python
echo.
echo  ERROR: Python could not be installed automatically.
echo  Install Python 3.12 from https://www.python.org/downloads/ (tick "Add python.exe to PATH"),
echo  then run this file again.
pause
exit /b 1

:have_python
echo  Using %PY%

rem ---------------------------------------------------------------- create venv
if not exist "%VENV%\Scripts\python.exe" (
    echo  Creating private environment in .venv ...
    %PY% -m venv "%VENV%"
    if errorlevel 1 goto fail
)
"%VENV%\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
if errorlevel 1 goto fail

rem ---------------------------------------------------------------- choose CPU / GPU packages
set "REQ=requirements.txt"
set "FLAVOR=CPU"
if /i "%MODE%"=="cpu" goto install
where nvidia-smi >nul 2>&1 && set "REQ=requirements-gpu.txt"
if exist "%SystemRoot%\System32\nvidia-smi.exe" set "REQ=requirements-gpu.txt"
if "%REQ%"=="requirements-gpu.txt" set "FLAVOR=NVIDIA GPU"

:install
echo  Installing packages for %FLAVOR% (this takes a few minutes the first time)...
"%VENV%\Scripts\python.exe" -m pip install -r "%REQ%" --disable-pip-version-check
if not errorlevel 1 goto installed
if "%REQ%"=="requirements.txt" goto fail
echo  GPU packages failed to install - falling back to the CPU build.
"%VENV%\Scripts\python.exe" -m pip uninstall -y onnxruntime-gpu >nul 2>&1
set "REQ=requirements.txt"
set "FLAVOR=CPU"
"%VENV%\Scripts\python.exe" -m pip install -r "%REQ%" --disable-pip-version-check
if errorlevel 1 goto fail

:installed
> "%MARKER%" echo %REQ%
copy /y "%REQ%" "%VENV%\installed_requirements.txt" >nul
echo  Setup complete (%FLAVOR%).
echo.
goto launch

rem ---------------------------------------------------------------- after an update: new packages?
:check_packages
set /p REQ=<"%MARKER%"
rem v1.0.x markers hold the flavour name instead of the file name
if /i "%REQ%"=="NVIDIA GPU" set "REQ=requirements-gpu.txt"
if /i "%REQ%"=="CPU" set "REQ=requirements.txt"
if not exist "%REQ%" set "REQ=requirements.txt"
fc /b "%REQ%" "%VENV%\installed_requirements.txt" >nul 2>&1
if not errorlevel 1 goto launch
echo  MorseMate was updated - installing new packages...
"%VENV%\Scripts\python.exe" -m pip install -r "%REQ%" --disable-pip-version-check
if errorlevel 1 goto fail
copy /y "%REQ%" "%VENV%\installed_requirements.txt" >nul

rem ---------------------------------------------------------------- launch
:launch
set "PYTHONPATH=%APPDIR%src"
if /i "%MODE%"=="debug" goto debug
start "" "%VENV%\Scripts\pythonw.exe" -m morsemate
exit /b 0

:debug
echo  Starting MorseMate in debug mode - errors will show here.
"%VENV%\Scripts\python.exe" -m morsemate
set "RC=%errorlevel%"
echo.
echo  MorseMate exited with code %RC%.
pause
exit /b %RC%

:fail
echo.
echo  ERROR: setup failed. Check your internet connection and run this file again.
echo  To start over, run:  Run_MorseMate.bat reset
pause
exit /b 1
