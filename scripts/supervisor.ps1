param(
    [string]$ProjectRoot = (Resolve-Path "$PSScriptRoot\..").Path,
    [int]$CheckIntervalSeconds = 5
)

$ErrorActionPreference = "Stop"
Set-Location $ProjectRoot
$escapedProjectRoot = $ProjectRoot.Replace("'", "''")

function Import-DotEnv {
    param([string]$Path)
    if (-not (Test-Path $Path)) {
        return
    }
    Get-Content -Path $Path | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#")) {
            return
        }
        $eqIndex = $line.IndexOf("=")
        if ($eqIndex -lt 1) {
            return
        }
        $name = $line.Substring(0, $eqIndex).Trim()
        $value = $line.Substring($eqIndex + 1).Trim()
        if ($value.StartsWith('"') -and $value.EndsWith('"') -and $value.Length -ge 2) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        Set-Item -Path "env:$name" -Value $value
    }
}

function Env-Bool {
    param(
        [string]$Name,
        [bool]$Default = $false
    )
    $raw = [Environment]::GetEnvironmentVariable($Name)
    if ([string]::IsNullOrWhiteSpace($raw)) {
        return $Default
    }
    return @("1", "true", "yes", "on").Contains($raw.Trim().ToLowerInvariant())
}

function Start-ManagedProcess {
    param(
        [string]$Name,
        [string]$Command,
        [string]$WorkingDirectory,
        [string]$LogFile
    )

    $escapedLog = $LogFile.Replace("'", "''")
    $wrappedCommand = "& { $Command } *>> '$escapedLog'"
    Write-Host "$(Get-Date -Format s) start ${Name}: $Command"
    return Start-Process `
        -FilePath "powershell.exe" `
        -ArgumentList @("-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", $wrappedCommand) `
        -WindowStyle Hidden `
        -WorkingDirectory $WorkingDirectory `
        -PassThru
}

$envFile = Join-Path $ProjectRoot ".env"
Import-DotEnv -Path $envFile

$intervalRaw = [Environment]::GetEnvironmentVariable("SUPERVISOR_CHECK_INTERVAL_SECONDS")
if ($intervalRaw -match "^\d+$" -and [int]$intervalRaw -gt 0) {
    $CheckIntervalSeconds = [int]$intervalRaw
}

$logsDir = Join-Path $ProjectRoot "data\logs"
$supervisorLogDir = Join-Path $logsDir "supervisor"
New-Item -ItemType Directory -Force -Path $supervisorLogDir | Out-Null

$pidFile = Join-Path $ProjectRoot "data\supervisor.pid"
if (Test-Path $pidFile) {
    $oldPidRaw = (Get-Content -Path $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($oldPidRaw -match "^\d+$") {
        $oldProcess = Get-Process -Id ([int]$oldPidRaw) -ErrorAction SilentlyContinue
        if ($oldProcess) {
            Write-Host "Supervisor already running with PID $oldPidRaw"
            exit 1
        }
    }
    Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
}
Set-Content -Path $pidFile -Value $PID -Encoding ascii

$tunnelEnabled = Env-Bool -Name "TUNNEL_ENABLED" -Default $false
$tunnelCommand = [Environment]::GetEnvironmentVariable("TUNNEL_COMMAND")
if ($tunnelEnabled -and [string]::IsNullOrWhiteSpace($tunnelCommand)) {
    Write-Host "TUNNEL_ENABLED=true but TUNNEL_COMMAND is empty. Tunnel component disabled."
    $tunnelEnabled = $false
}

$components = @(
    @{
        Name = "server"
        Command = "Set-Location '$escapedProjectRoot'; py -3 -m app.server"
    },
    @{
        Name = "worker"
        Command = "Set-Location '$escapedProjectRoot'; py -3 -m app.worker"
    }
)

if ($tunnelEnabled) {
    $components += @{
        Name = "tunnel"
        Command = "Set-Location '$escapedProjectRoot'; $tunnelCommand"
    }
}

$managed = @{}
foreach ($component in $components) {
    $name = [string]$component.Name
    $cmd = [string]$component.Command
    $logFile = Join-Path $supervisorLogDir "$name.log"
    $managed[$name] = Start-ManagedProcess `
        -Name $name `
        -Command $cmd `
        -WorkingDirectory $ProjectRoot `
        -LogFile $logFile
}

try {
    while ($true) {
        foreach ($component in $components) {
            $name = [string]$component.Name
            $cmd = [string]$component.Command
            $proc = $managed[$name]
            if ($null -eq $proc -or $proc.HasExited) {
                $exitCode = if ($null -ne $proc) { $proc.ExitCode } else { "unknown" }
                Write-Host "$(Get-Date -Format s) restart $name (last exit: $exitCode)"
                $logFile = Join-Path $supervisorLogDir "$name.log"
                $managed[$name] = Start-ManagedProcess `
                    -Name $name `
                    -Command $cmd `
                    -WorkingDirectory $ProjectRoot `
                    -LogFile $logFile
            }
        }
        Start-Sleep -Seconds $CheckIntervalSeconds
    }
}
finally {
    foreach ($proc in $managed.Values) {
        if ($null -ne $proc -and -not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
}
