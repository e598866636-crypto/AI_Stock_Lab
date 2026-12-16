@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0移除每日自動資料更新排程.ps1"
echo.
pause
endlocal
