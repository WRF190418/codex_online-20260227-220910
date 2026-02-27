param(
    [string]$ProjectRoot = (Resolve-Path "$PSScriptRoot\..").Path
)

$ErrorActionPreference = "Stop"

function Stop-ProcessTree {
    param([int]$RootPid)

    $children = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.ParentProcessId -eq $RootPid } |
        Select-Object -ExpandProperty ProcessId

    foreach ($childPid in $children) {
        Stop-ProcessTree -RootPid ([int]$childPid)
    }

    $proc = Get-Process -Id $RootPid -ErrorAction SilentlyContinue
    if ($proc) {
        Stop-Process -Id $RootPid -Force -ErrorAction SilentlyContinue
    }
}

function Stop-OrphanManagedProcesses {
    param([string]$Root)

    $escaped = [Regex]::Escape($Root)
    $managed = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -eq "powershell.exe" -and
            $_.CommandLine -match $escaped -and
            ($_.CommandLine -match "app\.server" -or $_.CommandLine -match "app\.worker" -or $_.CommandLine -match "cloudflared")
        }

    foreach ($proc in $managed) {
        Stop-ProcessTree -RootPid ([int]$proc.ProcessId)
    }

    # Defensive cleanup: kill direct python module runners if still left behind.
    $py = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -eq "python.exe" -and
            ($_.CommandLine -match "-m app\.server" -or $_.CommandLine -match "-m app\.worker")
        }
    foreach ($proc in $py) {
        Stop-Process -Id ([int]$proc.ProcessId) -Force -ErrorAction SilentlyContinue
    }

    $cf = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -eq "cloudflared.exe" -and
            $_.CommandLine -match "tunnel --url http://127\.0\.0\.1:8000"
        }
    foreach ($proc in $cf) {
        Stop-Process -Id ([int]$proc.ProcessId) -Force -ErrorAction SilentlyContinue
    }
}

$pidFile = Join-Path $ProjectRoot "data\supervisor.pid"
if (-not (Test-Path $pidFile)) {
    Stop-OrphanManagedProcesses -Root $ProjectRoot
    Write-Host "No supervisor.pid found. Orphan managed processes cleanup done."
    exit 0
}

$pidRaw = Get-Content -Path $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1
if ($pidRaw -notmatch "^\d+$") {
    Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
    Write-Host "Invalid supervisor.pid removed."
    exit 0
}

$proc = Get-Process -Id ([int]$pidRaw) -ErrorAction SilentlyContinue
if ($proc) {
    Stop-ProcessTree -RootPid ([int]$pidRaw)
    Stop-OrphanManagedProcesses -Root $ProjectRoot
    Write-Host "Stopped supervisor PID $pidRaw and managed children."
} else {
    Stop-OrphanManagedProcesses -Root $ProjectRoot
    Write-Host "Supervisor process not running. Cleaned orphan managed processes."
}

Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
