param([string]$Python)

$ErrorActionPreference = 'Stop'
$venv = Join-Path $PSScriptRoot '.venv'
$requirements = Join-Path $PSScriptRoot 'requirements.txt'
$versionCheck = "import struct, sys; sys.exit(0 if sys.version_info[:2] == (3, 11) and struct.calcsize('P') == 8 else 1)"

if (-not $Python) {
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
        throw 'Python 3.11 x64 is required. Install it with the Python launcher or pass -Python with the full path to python.exe.'
    }
    $Python = 'py'
    $launcherArgs = @('-3.11')
} else {
    $launcherArgs = @()
}

& $Python @launcherArgs -c $versionCheck
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 x64 is required.' }

$venvPython = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    & $Python @launcherArgs -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create .venv.' }
}

& $venvPython -c $versionCheck
if ($LASTEXITCODE -ne 0) { throw 'Existing .venv uses a different Python version. Move it aside and run setup.ps1 again.' }

& $venvPython -m pip install -r $requirements
if ($LASTEXITCODE -ne 0) { throw 'Could not install dependencies.' }

Write-Host 'Moon is installed. Run .\run.ps1 to start it.'
