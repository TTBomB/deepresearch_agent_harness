param([switch]$SkipNeo4j)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location -LiteralPath $ProjectRoot
# src 布局：后端进程需要从 src 目录定位 deepresearch_agent 包
$env:PYTHONPATH = Join-Path $ProjectRoot "src"
$PythonCommand = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $PythonCommand)) { $PythonCommand = "python" }

if (-not (Test-Path -LiteralPath ".env")) { throw "Missing .env. Copy .env.example and configure backend keys first." }
if (-not $SkipNeo4j) { docker compose up -d neo4j }
& $PythonCommand -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw "Database migration failed; services were not started." }

$RunDir = Join-Path $ProjectRoot ".local-run"
New-Item -ItemType Directory -Force -Path $RunDir | Out-Null
$Backend = Start-Process -FilePath $PythonCommand -ArgumentList @("-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "8000", "--workers", "1") -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $RunDir "backend.log") -RedirectStandardError (Join-Path $RunDir "backend.err.log")
$NodeCommand = (Get-Command "node.exe" -ErrorAction Stop).Source
$ViteEntry = Join-Path $ProjectRoot "frontend\node_modules\vite\bin\vite.js"
$Frontend = Start-Process -FilePath $NodeCommand -ArgumentList @("`"$ViteEntry`"", "--host", "127.0.0.1", "--strictPort") -WorkingDirectory (Join-Path $ProjectRoot "frontend") -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $RunDir "frontend.log") -RedirectStandardError (Join-Path $RunDir "frontend.err.log")
Set-Content -LiteralPath (Join-Path $RunDir "backend.pid") -Value $Backend.Id
Set-Content -LiteralPath (Join-Path $RunDir "frontend.pid") -Value $Frontend.Id
Write-Host "Started http://127.0.0.1:5173 (backend PID $($Backend.Id), frontend PID $($Frontend.Id))"
