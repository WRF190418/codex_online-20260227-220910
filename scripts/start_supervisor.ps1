param(
    [string]$ProjectRoot = (Resolve-Path "$PSScriptRoot\..").Path,
    [switch]$Foreground
)

$supervisor = Join-Path $ProjectRoot "scripts\supervisor.ps1"
if (-not (Test-Path $supervisor)) {
    throw "supervisor script not found: $supervisor"
}

if ($Foreground) {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $supervisor -ProjectRoot $ProjectRoot
    exit $LASTEXITCODE
}

$proc = Start-Process `
    -FilePath "powershell.exe" `
    -ArgumentList @("-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", $supervisor, "-ProjectRoot", $ProjectRoot) `
    -WindowStyle Hidden `
    -PassThru

Write-Host "Started supervisor in hidden mode. PID=$($proc.Id)"
