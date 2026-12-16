# Register a weekday Windows Task Scheduler job for TQAI automatic data ingestion.
# Stale/missing tickers are refreshed first; remaining quota rotates fairly through the universe.
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) {
    throw "找不到 .venv Python：$Python。請先雙擊 啟動TQAI.bat 完成依賴安裝。"
}
$TaskName = 'TQAI-Pro-AutoDataSync'
$Arguments = ('-m research.auto_data_sync --profile daily --universe directory --max-tickers 300 --batch-size 20 --batch-pause 0.5 --news-max-tickers 20 --project-root "{0}"' -f $Root)
$Action = New-ScheduledTaskAction -Execute $Python -Argument $Arguments -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At '7:15PM'
$Settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3)
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Description 'TQAI Pro 每日自動更新股票名錄、輪替歷史日 K、加權指數，以及到期的 TDCC 集保持股。' -Force | Out-Null
Write-Host "已建立排程：$TaskName" -ForegroundColor Green
Write-Host '執行時間：週一至週五 19:15；電腦需開機且目前使用者已登入。'
Write-Host '每次最多更新 300 檔、每批 20 檔、批次間隔 0.5 秒；先補缺漏／過期資料再輪替。'
Write-Host "手動測試：Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "查詢排程：Get-ScheduledTaskInfo -TaskName '$TaskName'"
