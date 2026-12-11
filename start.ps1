$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$run = Join-Path $root 'run'
$stateFile = Join-Path $run 'platform.json'
if (-not (Test-Path -LiteralPath $python)) { throw 'Project virtual environment is missing. Create .venv and install requirements.txt.' }
$enableMcp = -not [string]::IsNullOrWhiteSpace($env:MCP_API_TOKEN)

if (-not $enableMcp) {
    Write-Host 'MCP credential not configured. Starting standalone platform.'
}
& $python -c 'import fastapi,streamlit,chromadb,jieba,rank_bm25,yaml,mcp'
if ($LASTEXITCODE -ne 0) { throw 'Required dependencies are missing. Install requirements.txt.' }
New-Item -ItemType Directory -Path $run -Force | Out-Null
if (Test-Path -LiteralPath $stateFile) {
    & (Join-Path $root 'status.ps1')
    throw 'A platform state file already exists. Stop or inspect it before starting.'
}
$ports = @(8000,8501)

if ($enableMcp) {
    $ports += 8001
}

foreach ($port in $ports) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { throw "Port $port is already in use." }
}
& $python -c 'from core.auth import init as a; from core.conversations import init as c; from core.task_center import init as t; a(); c(); t()'
if ($LASTEXITCODE -ne 0) { throw 'Database initialization failed.' }
$services = @()
try {
    $definitions = @(
        @{name='api'; arguments='-m uvicorn api:app --host 127.0.0.1 --port 8000'},
        @{name='streamlit'; arguments='-m streamlit run dashboard.py --server.address 127.0.0.1 --server.port 8501 --server.headless true'},
        @{name='mcp'; arguments='mcp_server.py --transport http'}
    )
    if (-not $enableMcp) {
        $definitions = @(
            $definitions | Where-Object {
                $_.name -ne 'mcp'
            }
        )
    }

    foreach ($item in $definitions) {
        $stdout = Join-Path $run ($item.name + '.out.log')
        $stderr = Join-Path $run ($item.name + '.err.log')
        $process = Start-Process -FilePath $python -ArgumentList $item.arguments -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
        $services += @{name=$item.name; pid=$process.Id; started=$process.StartTime.ToUniversalTime().ToString('o'); executable=$python}
    }
    @{services=$services; root=$root} | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $stateFile -Encoding UTF8
    $deadline = (Get-Date).AddSeconds(120)
    $ready = $false

    while ((Get-Date) -lt $deadline) {

        foreach ($item in $services) {

            if (-not (
                Get-Process -Id $item.pid `
                    -ErrorAction SilentlyContinue
            )) {
                throw ($item.name + ' exited. Check run logs.')
            }
        }

        try {

            $apiHealth = Invoke-WebRequest `
                -Uri 'http://127.0.0.1:8000/health' `
                -UseBasicParsing `
                -TimeoutSec 3

            $uiHealth = Invoke-WebRequest `
                -Uri 'http://127.0.0.1:8501/_stcore/health' `
                -UseBasicParsing `
                -TimeoutSec 3

            $mcpReady = $true

            if ($enableMcp) {

                $mcpReady = [bool](
                    Get-NetTCPConnection `
                        -LocalPort 8001 `
                        -State Listen `
                        -ErrorAction SilentlyContinue
                )
            }

            if (
                $apiHealth.StatusCode -eq 200 -and
                $uiHealth.StatusCode -eq 200 -and
                $mcpReady
            ) {
                $ready = $true
                break
            }

        } catch {
            # Services may still be initializing.
        }

        Start-Sleep -Seconds 2
    }

    if (-not $ready) {
        throw 'Startup health checks failed. Inspect run logs.'
    }

    Write-Host ''
    Write-Host 'Universal Knowledge Platform started.'
    Write-Host 'Workspace: http://127.0.0.1:8501'
    Write-Host 'API: http://127.0.0.1:8000'

    if ($enableMcp) {
        Write-Host 'MCP: http://127.0.0.1:8001/mcp'
    } else {
        Write-Host 'MCP: disabled'
    }

} catch {
    foreach ($item in $services) { Stop-Process -Id $item.pid -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath $stateFile -ErrorAction SilentlyContinue
    throw
}
