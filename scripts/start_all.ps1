param(
    [string]$ProjectRoot = (Resolve-Path "$PSScriptRoot\\..").Path,
    [switch]$UseSupervisor,
    [switch]$Visible
)

$escapedProjectRoot = $ProjectRoot.Replace("'", "''")

if ($UseSupervisor) {
    $script = Join-Path $ProjectRoot "scripts\\start_supervisor.ps1"
    if ($Visible) {
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -ProjectRoot $ProjectRoot -Foreground
    } else {
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -ProjectRoot $ProjectRoot
    }
    exit 0
}

if ($Visible) {
    $serverCmd = "Set-Location '$escapedProjectRoot'; py -3 -m app.server"
    $workerCmd = "Set-Location '$escapedProjectRoot'; py -3 -m app.worker"
    Start-Process powershell -ArgumentList "-NoExit", "-Command", $serverCmd | Out-Null
    Start-Process powershell -ArgumentList "-NoExit", "-Command", $workerCmd | Out-Null
    Write-Host "Started server and worker in visible PowerShell windows."
    exit 0
}

$server = Start-Process -FilePath "py" -ArgumentList @("-3", "-m", "app.server") -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru
$worker = Start-Process -FilePath "py" -ArgumentList @("-3", "-m", "app.worker") -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru
Write-Host "Started server PID=$($server.Id), worker PID=$($worker.Id) in hidden mode."
