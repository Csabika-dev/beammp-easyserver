@echo off
title BeamMP EasyServer - Install
rem 1.26.0: started from inside the zip, Windows copies only this one file to a temp folder,
rem so install.ps1 is missing. Say so and wait, instead of a window that flashes and closes.
if exist "%~dp0install.ps1" goto run
echo.
echo   Unzip the folder first.
echo.
echo   This file was opened straight from the zip, so the rest of the installer is missing.
echo     1. Close this window.
echo     2. Right-click the zip file and choose "Extract All", then click "Extract".
echo     3. Open the new folder and double-click Install-BeamMP-Server.bat there.
echo.
pause
exit 1
:run
echo Starting BeamMP EasyServer setup... (click "Yes" if Windows asks for permission)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
rem "exit", not "exit /b": a file with "&" in its name dropped on this file leaves text
rem on cmd's own command line, and cmd would run that text as soon as this file ends.
exit %ERRORLEVEL%
