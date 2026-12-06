$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
& "$ProjectRoot/.venv/Scripts/python.exe" "$ProjectRoot/scripts/check.py"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
