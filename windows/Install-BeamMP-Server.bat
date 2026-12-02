@echo off
title BeamMP EasyServer - Install
echo Starting BeamMP EasyServer setup... (click "Yes" if Windows asks for permission)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
rem "exit", not "exit /b": a file with "&" in its name dropped on this file leaves text
rem on cmd's own command line, and cmd would run that text as soon as this file ends.
exit %ERRORLEVEL%
