$ErrorActionPreference = 'Stop'
$TaskName = 'TQAI-Pro-AutoDataSync'
$Task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Task) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "已移除排程：$TaskName" -ForegroundColor Green
} else {
    Write-Host "找不到排程：$TaskName"
}
