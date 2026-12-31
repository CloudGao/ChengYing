@echo off
setlocal
cd /d "%~dp0"
set "CHENGYING_GENERATE=1"
set "CHENGYING_SW=1"
".venv\Scripts\python.exe" -X utf8 player.py %*
if errorlevel 1 pause
