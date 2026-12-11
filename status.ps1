$stateFile = Join-Path $PSScriptRoot 'run\platform.json'
if (-not (Test-Path -LiteralPath $stateFile)) { Write-Host 'Platform not started by start.ps1.'; exit 0 }
$state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
foreach ($item in $state.services) {
    $process = Get-Process -Id $item.pid -ErrorAction SilentlyContinue
    $running = $process -and $process.StartTime.ToUniversalTime().ToString('o') -eq $item.started -and $process.Path -eq $item.executable
    Write-Host "$($item.name): $(if ($running) {'running'} else {'stopped'}) (PID $($item.pid))"
}
try {
    $response = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 3
    Write-Host "API health: $($response.StatusCode)"
} catch { Write-Host 'API health: unavailable' }


try {

    $response = Invoke-WebRequest `
        -Uri 'http://127.0.0.1:8501/_stcore/health' `
        -UseBasicParsing `
        -TimeoutSec 3

    Write-Host "UI health: $($response.StatusCode)"

} catch {
    Write-Host 'UI health: unavailable'
}

if (Get-NetTCPConnection -LocalPort 8001 `
        -State Listen -ErrorAction SilentlyContinue) {

    Write-Host 'MCP listener: available'

} else {

    Write-Host 'MCP listener: disabled or unavailable'
}
