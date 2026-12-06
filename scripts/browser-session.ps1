[CmdletBinding()]
param(
    [Parameter(Position=0)]
    [ValidateSet("1", "2", "3", "4", "5", "bro-1", "bro-2", "bro-3", "bro-4", "bro-5")]
    [string]$Browser = "1",

    [Parameter(Position=1)]
    [ValidateSet("all", "instagram", "twitter", "x", "tiktok", "chatgpt")]
    [string]$Platform = "all"
)

$ErrorActionPreference = 'Stop'
$cliperRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $cliperRoot

# Normalize profile name
$profile = if ($Browser.StartsWith("bro-")) { $Browser } else { "bro-$Browser" }

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " Launching Browser Session: $profile                      " -ForegroundColor Green
Write-Host " Target Platform(s): $Platform                            " -ForegroundColor Yellow
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "Sign in to your accounts in the opened browser window."
Write-Host "When done, close the browser window to save the session.`n"

& "$cliperRoot/.venv/Scripts/python.exe" -m cliper browser-login --profile $profile --platform $Platform
