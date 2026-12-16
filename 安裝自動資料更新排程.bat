@echo off
setlocal
cd /d "%~dp0"
echo 正在安裝 TQAI Pro 每週一至週五 19:15 自動資料更新排程...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0安裝每日自動資料更新排程.ps1"
if errorlevel 1 (
  echo.
  echo 排程安裝失敗。請確認 .venv 已建立，並以一般使用者帳號執行。
  pause
  exit /b 1
)
echo.
echo 排程已安裝。下次執行時間請查看工作排程器中的 TQAI-Pro-AutoDataSync。
pause
endlocal
