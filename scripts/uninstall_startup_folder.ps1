$startupDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
$launcherVbsPath = Join-Path $startupDir "FeishuCodexRemoteDesign.vbs"
$launcherCmdPath = Join-Path $startupDir "FeishuCodexRemoteDesign.cmd"

if (Test-Path $launcherVbsPath) {
    Remove-Item -Path $launcherVbsPath -Force
    Write-Host "Removed startup folder launcher: $launcherVbsPath"
}

if (Test-Path $launcherCmdPath) {
    Remove-Item -Path $launcherCmdPath -Force
    Write-Host "Removed legacy startup folder launcher: $launcherCmdPath"
}

if (-not (Test-Path $launcherVbsPath) -and -not (Test-Path $launcherCmdPath)) {
    Write-Host "Startup folder launcher not found."
}
