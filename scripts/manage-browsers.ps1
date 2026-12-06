$ErrorActionPreference = 'Continue'
$cliperRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $cliperRoot

function Show-Header {
    Clear-Host
    Write-Host "=========================================================================" -ForegroundColor Cyan
    Write-Host "              CLIPER 5-BROWSER MULTI-ACCOUNT MANAGER                    " -ForegroundColor Green
    Write-Host "   5 Chromium Browsers x 3 Platforms = 15 Social Media Accounts          " -ForegroundColor Yellow
    Write-Host "=========================================================================" -ForegroundColor Cyan
}

while ($true) {
    Show-Header
    & "$cliperRoot/.venv/Scripts/python.exe" -m cliper browser-status
    
    Write-Host "`nChoose an option:" -ForegroundColor White
    Write-Host "  [1] Launch bro-1 (Browser Session 1: Instagram #1, X #1, TikTok #1)" -ForegroundColor Cyan
    Write-Host "  [2] Launch bro-2 (Browser Session 2: Instagram #2, X #2, TikTok #2)" -ForegroundColor Cyan
    Write-Host "  [3] Launch bro-3 (Browser Session 3: Instagram #3, X #3, TikTok #3)" -ForegroundColor Cyan
    Write-Host "  [4] Launch bro-4 (Browser Session 4: Instagram #4, X #4, TikTok #4)" -ForegroundColor Cyan
    Write-Host "  [5] Launch bro-5 (Browser Session 5: Instagram #5, X #5, TikTok #5)" -ForegroundColor Cyan
    Write-Host "  [S] Refresh Status" -ForegroundColor Green
    Write-Host "  [Q] Quit" -ForegroundColor DarkGray
    
    $choice = Read-Host "`nEnter selection"
    if ($choice -match '^[1-5]$') {
        $p = "bro-$choice"
        Write-Host "`nLaunching $p with all 3 platform tabs..." -ForegroundColor Green
        & "$cliperRoot/.venv/Scripts/python.exe" -m cliper browser-login --profile $p --platform all
    }
    elseif ($choice -eq 'S' -or $choice -eq 's') {
        continue
    }
    elseif ($choice -eq 'Q' -or $choice -eq 'q') {
        break
    }
}
