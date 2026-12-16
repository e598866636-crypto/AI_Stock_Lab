@echo off
setlocal
cd /d "%~dp0"
echo ========================================
echo TQAI Pro Enterprise v2.9.20 - Launcher
echo ========================================
if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Creating Python virtual environment...
  python -m venv .venv
  if errorlevel 1 goto :error
  echo [2/3] Installing runtime dependencies...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  if errorlevel 1 goto :error
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto :error
) else (
  echo Found existing .venv; skipping dependency reinstall.
)
echo [3/3] Starting Streamlit...
".venv\Scripts\python.exe" -m streamlit run app.py
if errorlevel 1 goto :error
goto :end
:error
echo.
echo Startup failed. Please read the error above and verify Python/network/requirements.
pause
:end
endlocal
