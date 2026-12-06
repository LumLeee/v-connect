param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('backend', 'frontend', 'notifications', 'matching-ai')]
    [string]$Target
)
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $ProjectRoot
try {
    if ($Target -eq 'backend') {
        & "$ProjectRoot/.venv/Scripts/python.exe" backend/manage.py runserver 127.0.0.1:8000
    } elseif ($Target -eq 'notifications') {
        & "$ProjectRoot/.venv/Scripts/python.exe" backend/manage.py process_notifications --loop
    } elseif ($Target -eq 'matching-ai') {
        & "$ProjectRoot/.venv/Scripts/python.exe" backend/manage.py precompute_matching_embeddings --loop
    } else {
        Set-Location "$ProjectRoot/frontend"
        & npm.cmd run dev
    }
    if ($LASTEXITCODE -ne 0) { throw "Development server exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
