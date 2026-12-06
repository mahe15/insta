@echo off
title CLIPER - Open ChatGPT Browser
cd /d "%~dp0"
echo ==========================================================
echo  Opening ChatGPT in CLIPER's Existing Browser Session
echo  Profile: data/browsers/chatgpt-profile
echo  URL:     https://chatgpt.com/
echo ==========================================================
echo.
if exist .venv\Scripts\python.exe (
    .venv\Scripts\python.exe -m cliper chatgpt-open
) else (
    python -m cliper chatgpt-open
)
pause
