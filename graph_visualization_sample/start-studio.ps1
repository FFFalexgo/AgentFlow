$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    throw "npm was not found. Install Node.js, then run this script again."
}

if (-not (Test-Path "node_modules")) {
    Write-Host "Installing studio dependencies..."
    & npm.cmd install
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}

Write-Host "Starting Policy Graph Studio at http://127.0.0.1:4178"
Write-Host "Press Ctrl+C to shut it down."

& npm.cmd run dev -- --host 127.0.0.1 --port 4178 --strictPort
exit $LASTEXITCODE
