@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" tools\diagnose_data_source.py %*
) else (
  python tools\diagnose_data_source.py %*
)
pause
