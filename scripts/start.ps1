[CmdletBinding()]
param([switch]$Setup, [switch]$NoSchedule, [switch]$SkipTranslator)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    $install = $Setup -or !(Test-Path -LiteralPath '.venv\Scripts\python.exe')
    if ($install) {
        uv sync --frozen --python 3.12
        if ($LASTEXITCODE) { throw 'Python dependency installation failed' }
        if (!$SkipTranslator) {
            & '.\.venv\Scripts\python.exe' -X utf8 -m pids install-translator
            if ($LASTEXITCODE) { Write-Warning 'Offline translation unavailable. Using Chinese topic summaries.' }
        }
    }
    if ($Setup -or !(Test-Path -LiteralPath 'web\dist\index.html')) {
        npm.cmd --prefix web ci --no-audit --no-fund
        if ($LASTEXITCODE) { throw 'Frontend dependency installation failed' }
        npm.cmd --prefix web run build
        if ($LASTEXITCODE) { throw 'Frontend build failed' }
    }
    $options = @()
    if ($NoSchedule) { $options += '--no-schedule' }
    # Shortcuts always use this checkout's default data directory.
    $defaultData = Join-Path (Get-Location).Path 'data'
    $useDesktop = $install -and $env:OS -eq 'Windows_NT'
    if ($useDesktop -and $env:PULSAR_DATA) {
        $data = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($env:PULSAR_DATA)
        $useDesktop = $data.TrimEnd('\') -eq $defaultData
    }
    if ($useDesktop) {
        & '.\.venv\Scripts\python.exe' -X utf8 -m pids.startup setup @options
        if ($LASTEXITCODE) { throw 'Pulsar setup did not finish. Check the message above or data\pulsar.log.' }
        return
    }
    Write-Host 'Pulsar  http://127.0.0.1:8765/   Ctrl+C to stop'
    & '.\.venv\Scripts\python.exe' -X utf8 -m pids serve @options
    if ($LASTEXITCODE) { throw 'Server stopped with errors. See data\pulsar.log' }
} finally {
    Pop-Location
}
