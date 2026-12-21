$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run setup.ps1 first.' }

Push-Location -LiteralPath $PSScriptRoot
try {
    & $python -m moon
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
