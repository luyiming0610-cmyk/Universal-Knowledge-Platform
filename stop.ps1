$ErrorActionPreference = 'Stop'
$stateFile = Join-Path $PSScriptRoot 'run\platform.json'
if (-not (Test-Path -LiteralPath $stateFile)) { Write-Host 'No platform state file.'; exit 0 }
$state = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
foreach ($item in $state.services) {
    $process = Get-Process -Id $item.pid -ErrorAction SilentlyContinue
    if (-not $process) { continue }
    $sameStart = $process.StartTime.ToUniversalTime().ToString('o') -eq $item.started
    $samePath = $process.Path -eq $item.executable
    if ($sameStart -and $samePath) { Stop-Process -Id $item.pid -ErrorAction Stop }
    else { Write-Warning "Skipped PID $($item.pid): process identity differs from recorded service." }
}
Remove-Item -LiteralPath $stateFile
Start-Sleep -Seconds 2

$restoreFile = Join-Path $PSScriptRoot 'run\restore_request.json'

if (Test-Path -LiteralPath $restoreFile) {
    Write-Warning 'An old restore request exists. It was not executed.'
    Write-Warning 'Use the explicit offline restore command.'
}

Write-Host 'Recorded platform services stopped.'
