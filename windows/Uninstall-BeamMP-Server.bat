@echo off
title BeamMP EasyServer - Uninstall
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Uninstall
rem "exit", not "exit /b": a file with "&" in its name dropped on this file leaves text
rem on cmd's own command line, and cmd would run that text as soon as this file ends.
exit %ERRORLEVEL%
