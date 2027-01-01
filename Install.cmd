@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3.13 -m venv .venv || exit /b 1
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --no-compile -r requirements.txt || exit /b 1
if /i "%~1"=="model" if not exist ".venv-neural\Scripts\python.exe" py -3.13 -m venv .venv-neural || exit /b 1
if /i "%~1"=="model" ".venv-neural\Scripts\python.exe" -m pip install --disable-pip-version-check --no-cache-dir --no-compile -r requirements-neural.txt || exit /b 1
if /i "%~1"=="model" ".venv\Scripts\python.exe" -B run.py fetch-model || exit /b 1
echo Sampaguita is ready. Read a workbook with: .venv\Scripts\python.exe -B run.py analyse "statements.xlsx"
