$ErrorActionPreference = 'Stop'
$cliperRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $cliperRoot

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " Opening ChatGPT in CLIPER's Existing Browser Session     " -ForegroundColor Green
Write-Host " Profile: data/browsers/chatgpt-profile                   " -ForegroundColor Yellow
Write-Host " URL:     https://chatgpt.com/                            " -ForegroundColor White
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "Your saved ChatGPT login and conversation history are active."
Write-Host "When finished, simply close the browser window.`n"

& "$cliperRoot/.venv/Scripts/python.exe" -m cliper chatgpt-open
exit $LASTEXITCODE
