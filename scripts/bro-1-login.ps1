$ErrorActionPreference = 'Stop'
$cliperRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $cliperRoot
& "$cliperRoot/.venv/Scripts/python.exe" -m cliper browser-login --profile bro-1 --platform all
