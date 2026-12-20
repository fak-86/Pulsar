[CmdletBinding()]
param([int]$Port = 8765)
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
$state = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/status" -TimeoutSec 5
if ($state.busy -ne $false) {
    throw 'Waiting for a task to finish. Please retry later.'
}
Stop-Process -Id $processId
Write-Host 'Pulsar stopped.'
