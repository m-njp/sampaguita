@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "LAB_PYTHON=python"
if exist ".venv\Scripts\python.exe" set "LAB_PYTHON=.venv\Scripts\python.exe"
set "OPEN_REPORT=--open"
if defined SAMPAGUITA_NO_PAUSE set "OPEN_REPORT="
"%LAB_PYTHON%" -B run.py %OPEN_REPORT% %*
set "result=%errorlevel%"
if not "%result%"=="0" echo Run failed. Saved reports may be from an earlier run.
if not defined SAMPAGUITA_NO_PAUSE pause
exit /b %result%
