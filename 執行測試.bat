@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Please run 啟動TQAI.bat once to create the Python environment first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip show pytest >nul 2>&1
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install pytest
  if errorlevel 1 goto :error
)
echo Running offline tests...
".venv\Scripts\python.exe" -m pytest -q
if errorlevel 1 goto :error
echo Checking Python syntax...
".venv\Scripts\python.exe" -m compileall -q .
if errorlevel 1 goto :error
echo Checking local data quality...
".venv\Scripts\python.exe" -m research.data_quality_report
if errorlevel 1 goto :error
echo.
echo Code tests and compile check complete. Data quality report may still show STALE if bundled data is outdated.
pause
goto :end
:error
echo Validation failed. Read the error above.
pause
exit /b 1
:end
endlocal
