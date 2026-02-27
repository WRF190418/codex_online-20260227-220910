param(
    [string]$ProjectRoot = (Resolve-Path "$PSScriptRoot\..").Path
)

$ErrorActionPreference = "Stop"

$startupDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
New-Item -ItemType Directory -Force -Path $startupDir | Out-Null

$launcherPath = Join-Path $startupDir "FeishuCodexRemoteDesign.vbs"
$supervisor = Join-Path $ProjectRoot "scripts\supervisor.ps1"
$legacyCmdPath = Join-Path $startupDir "FeishuCodexRemoteDesign.cmd"

if (-not (Test-Path $supervisor)) {
    throw "supervisor script not found: $supervisor"
}

$escapedSupervisor = $supervisor.Replace("""", """""")
$escapedProjectRoot = $ProjectRoot.Replace("""", """""")
$command = "powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""$escapedSupervisor"" -ProjectRoot ""$escapedProjectRoot"""
$content = @(
    "Set WshShell = CreateObject(""WScript.Shell"")",
    "WshShell.Run ""$command"", 0, False"
)

Set-Content -Path $launcherPath -Value $content -Encoding ascii
if (Test-Path $legacyCmdPath) {
    Remove-Item -Path $legacyCmdPath -Force -ErrorAction SilentlyContinue
}
Write-Host "Installed startup folder launcher: $launcherPath"
