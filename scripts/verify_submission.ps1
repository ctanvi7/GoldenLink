$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$python = Join-Path (Get-Location) ".venv312\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Python 3.12 environment missing." }
$oldDb = $env:DATABASE_URL
$oldRouting = $env:ENABLE_PUBLIC_ROAD_ROUTING
$oldToken = $env:DEMO_ACCESS_TOKEN
$tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("goldenlink-verify-" + [guid]::NewGuid() + ".db")
try {
    $env:DATABASE_URL = "sqlite:///" + ($tmp -replace '\\','/')
    $env:ENABLE_PUBLIC_ROAD_ROUTING = "false"
    $env:DEMO_ACCESS_TOKEN = ""
    & $python -m pytest backend_tests tests -q
    if ($LASTEXITCODE -ne 0) { throw "Python tests failed" }
    & $python -m examples.final_research_workflow --output results/goldenlink-workflow.json
    if ($LASTEXITCODE -ne 0) { throw "Research workflow failed" }
    Push-Location frontend
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
    } finally { Pop-Location }
    Write-Host "Local automated checks passed. External APIs, WebSocket device tests and hosted demo still need manual verification."
} finally {
    $env:DATABASE_URL = $oldDb
    $env:ENABLE_PUBLIC_ROAD_ROUTING = $oldRouting
    $env:DEMO_ACCESS_TOKEN = $oldToken
    Remove-Item $tmp -ErrorAction SilentlyContinue
}
