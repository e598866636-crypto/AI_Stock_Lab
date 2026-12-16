@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo 找不到 .venv，請先執行 啟動TQAI.bat 完成安裝。
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m research.auto_data_sync --profile daily --universe directory --max-tickers 150 --batch-size 20 --batch-pause 0.5 --project-root "%CD%"
set "SYNC_RC=%ERRORLEVEL%"
echo.
if "%SYNC_RC%"=="0" (
  echo 自動資料更新流程完成，請仍檢查各資料源狀態及最終資料品質。
) else (
  echo 自動資料更新回報非成功結束碼：%SYNC_RC%。請檢查 research\output\auto_data_sync_last_run.json 與 auto_data_sync.log。
)
echo 報告：research\output\auto_data_sync_last_run.json
echo 日誌：research\output\auto_data_sync.log
pause
exit /b %SYNC_RC%
