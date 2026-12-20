[CmdletBinding()]
param(
    [Parameter(Position=0)]
    [ValidateSet('status', 'enable', 'disable', 'remove', 'desktop', 'remove-desktop', 'open')]
    [string]$Action = 'status'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Run scripts\start.ps1 -Setup first' }
Push-Location -LiteralPath $root
try {
    & $python -X utf8 -m pids.startup $Action.ToLowerInvariant()
    if ($LASTEXITCODE) { throw 'Pulsar startup command failed.' }
} finally {
    Pop-Location
}
