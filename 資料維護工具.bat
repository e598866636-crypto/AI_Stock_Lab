@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  set "PY=.venv\Scripts\python.exe"
) else (
  set "PY=python"
)

:MENU
cls
echo ========================================================
echo   TQAI Pro v2.9.18 - 資料診斷與修復工具
echo ========================================================
echo  1. 只檢查資料品質（不修改資料）
echo  2. 同步官方全市場名錄 + 回填事件 ETF 身分
echo  3. 同步 TDCC 全市場集保持股快照
echo  4. 修復無效 OHLCV（先存原始證據，再嘗試來源更新）
echo  5. 只回填事件 ETF 身分（依現有官方名錄）
echo  0. 離開
echo.
set /p "OPT=請輸入選項："
if "%OPT%"=="1" goto AUDIT
if "%OPT%"=="2" goto DIRECTORY
if "%OPT%"=="3" goto SHAREHOLDING
if "%OPT%"=="4" goto REPAIR
if "%OPT%"=="5" goto BACKFILL
if "%OPT%"=="0" goto END
echo 無效選項。
pause
goto MENU

:AUDIT
"%PY%" -m research.data_maintenance --audit
goto DONE

:DIRECTORY
"%PY%" -m research.data_maintenance --refresh-directory --backfill-event-etf
goto DONE

:SHAREHOLDING
"%PY%" -m research.data_maintenance --sync-shareholding
goto DONE

:REPAIR
echo.
echo 注意：此操作會先保留無效行情原始值與原因，再嘗試從資料來源更新。
echo 更新後仍無法驗證的列會從有效行情表隔離，但原始列保留在 data_quality_quarantine。
set /p "CONFIRM=請先確認已備份 data\tqai.db。輸入 YES 繼續："
if /I not "%CONFIRM%"=="YES" goto MENU
"%PY%" -m research.data_maintenance --repair-invalid-ohlcv --confirm-quarantine
goto DONE

:BACKFILL
"%PY%" -m research.data_maintenance --backfill-event-etf
goto DONE

:DONE
echo.
echo 操作結束。完整輸出與資料品質報告請查看畫面路徑。
pause
goto MENU

:END
endlocal
exit /b 0
