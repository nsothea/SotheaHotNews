@echo off
chcp 65001 >nul
title Upload SotheaHotNews to GitHub
echo ========================================================
echo   SOTHEA HOT NEWS - UPLOADING CODE TO GITHUB...
echo ========================================================
echo.
cd /d "D:\AI_Project\News"
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd_HH:mm"') do set TS=%%i
"C:\Program Files\Git\cmd\git.exe" add -A
"C:\Program Files\Git\cmd\git.exe" commit -m "Update SotheaHotNews (%TS%): 3-Tier Content Engine & Auto-Sync"
"C:\Program Files\Git\cmd\git.exe" push -u origin main
echo.
if %errorlevel% equ 0 (
    echo ========================================================
    echo   [SUCCESS] Upload to GitHub Successful!
    echo   Repo: https://github.com/nsothea/SotheaHotNews
    echo ========================================================
) else (
    echo ========================================================
    echo   Please check your browser to Authorize / Sign In.
    echo ========================================================
)
echo.
pause
