@echo off
setlocal EnableExtensions
rem ===================================================================
rem  VU3INI MorseMate - update from GitHub (hamvu3ini/VU3INI-MorseMate)
rem  Works for the source copy (Run_MorseMate.bat). Installed copies can use
rem  the Updates button inside the program instead.
rem  Update_MorseMate.bat        ask before installing
rem  Update_MorseMate.bat yes    install without asking
rem ===================================================================
title VU3INI MorseMate - Update
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo MorseMate has not been set up yet - running Run_MorseMate.bat first.
    call "%~dp0Run_MorseMate.bat"
    exit /b
)
set "PYTHONPATH=%~dp0src"
set "ARGS=--update"
if /i "%~1"=="yes" set "ARGS=--update --yes"
"%PY%" -m morsemate %ARGS%
if errorlevel 1 (
    echo.
    echo Update failed - see the message above.
    pause
    exit /b 1
)
echo.
choice /c YN /m "Start MorseMate now"
if errorlevel 2 exit /b 0
call "%~dp0Run_MorseMate.bat"
