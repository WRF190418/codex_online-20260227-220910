param(
    [string]$TaskName = "FeishuCodexRemoteDesign",
    [string]$ProjectRoot = (Resolve-Path "$PSScriptRoot\..").Path,
    [switch]$AtStartup
)

$ErrorActionPreference = "Stop"

$supervisor = Join-Path $ProjectRoot "scripts\supervisor.ps1"
if (-not (Test-Path $supervisor)) {
    throw "supervisor script not found: $supervisor"
}

$taskCommand = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$supervisor`" -ProjectRoot `"$ProjectRoot`""
$scheduleType = if ($AtStartup) { "ONSTART" } else { "ONLOGON" }
$fallbackScript = Join-Path $ProjectRoot "scripts\install_startup_folder.ps1"

try {
    schtasks.exe /Create `
        /TN $TaskName `
        /TR $taskCommand `
        /SC $scheduleType `
        /F | Out-Host

    if ($LASTEXITCODE -ne 0) {
        throw "schtasks exit code: $LASTEXITCODE"
    }
    Write-Host "Installed startup task: $TaskName ($scheduleType)"
}
catch {
    Write-Warning "Failed to create scheduled task. Falling back to Startup folder launcher."
    if (-not (Test-Path $fallbackScript)) {
        throw "fallback script missing: $fallbackScript"
    }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $fallbackScript -ProjectRoot $ProjectRoot
}
