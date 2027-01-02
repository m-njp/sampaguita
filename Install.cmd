@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3.13 -m venv .venv || exit /b 1
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --no-compile -r requirements.txt || exit /b 1
if /i "%~1"=="model" ".venv\Scripts\python.exe" -B run.py fetch-local-model || exit /b 1
if exist "artifacts\qwen3.5-4b\Qwen3.5-4B-Q6_K.gguf" (
  echo Sampaguita is ready. Read a workbook with: .venv\Scripts\python.exe -B run.py analyse "statements.xlsx"
) else (
  echo Sampaguita is ready without its model. Add it with: Install.cmd model
  echo Or read a workbook by fixed rules: .venv\Scripts\python.exe -B run.py analyse "statements.xlsx" --engine rules
)
