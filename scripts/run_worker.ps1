param(
    [string]$ProjectRoot = (Resolve-Path "$PSScriptRoot\\..").Path
)

Set-Location $ProjectRoot
py -3 -m app.worker
