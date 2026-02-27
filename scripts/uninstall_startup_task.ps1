param(
    [string]$TaskName = "FeishuCodexRemoteDesign"
)

$ErrorActionPreference = "Stop"

schtasks.exe /Delete /TN $TaskName /F | Out-Host
Write-Host "Removed startup task: $TaskName"
