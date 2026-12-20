[CmdletBinding()]
param([ValidateRange(1, 65535)][int]$Port = 8765)
$ErrorActionPreference = 'Stop'
$listener = Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if (!$listener) {
    Write-Host 'Pulsar is not running on this port.'
    return
}
$processId = [int]$listener.OwningProcess
$service = Get-CimInstance Win32_Process -Filter "ProcessId=$processId"
if ($service.CommandLine -notmatch '\s-m\s+pids\s+serve(\s|$)') {
    throw 'The listener is not a Pulsar server.'
}
$origin = "http://127.0.0.1:$Port"
$health = Invoke-RestMethod -Uri "$origin/api/v1/health" -MaximumRedirection 0 -TimeoutSec 5
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    $instance = & '.\.venv\Scripts\python.exe' -X utf8 -c 'from pids.launch import instance; print(instance())'
    if ($LASTEXITCODE -or !$instance -or $health.service -ne 'Pulsar' -or $health.instance -ne $instance) {
        throw 'The listener does not belong to this Pulsar project and data directory.'
    }
} finally {
    Pop-Location
}

# Use the same busy checks and graceful exit as the web UI. Never kill a busy worker.
$worker = Get-Process -Id $processId
$request = @{
    Method = 'Post'
    Uri = "$origin/api/v1/shutdown"
    Headers = @{ Origin = $origin }
    ContentType = 'application/json'
    Body = '{"confirm":true}'
    TimeoutSec = 10
    MaximumRedirection = 0
    UseBasicParsing = $true
}
try {
    $response = Invoke-WebRequest @request
} catch {
    if ($_.Exception.Response.StatusCode -eq 409) {
        throw 'Pulsar is busy or already shutting down. Please retry later.'
    }
    throw
}
if ($response.StatusCode -ne 202 -or !$worker.WaitForExit(15000)) {
    throw 'Could not confirm Pulsar has stopped. Check the service status and log.'
}
Write-Host 'Pulsar stopped.'
