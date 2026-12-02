@echo off
setlocal DisableDelayedExpansion
title BeamMP EasyServer - Add mods
rem Drag mod .zip files onto this file. Double-click to open the mods folder.
rem The names go to add-mods.ps1 through the environment, one at a time, never as
rem text on a command line: cmd would run the part of a name after "&" as a command.
rem (%~dp0 is read first: "shift" moves %0 too.)
set "ES_ADDMODS_PS1=%~dp0add-mods.ps1"
set "ES_ADDMODS_N=0"
:next
set "ES_ADDMODS_ONE=%~1"
if not defined ES_ADDMODS_ONE goto run
set /a ES_ADDMODS_N+=1
set "ES_ADDMODS_%ES_ADDMODS_N%=%~1"
shift
goto next
:run
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ES_ADDMODS_PS1%"
rem "exit", not "exit /b": a dropped name with "&" in it leaves text on cmd's own
rem command line, and cmd would run that text as soon as this file ends.
exit %ERRORLEVEL%
