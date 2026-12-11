@echo off
rem Field path planner screen. Closing this window stops it.
chcp 65001 > nul
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONPATH=%~dp0src;%PYTHONPATH%
python -m dpo.field serve --open %*
if errorlevel 1 pause
