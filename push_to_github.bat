@echo off
chcp 65001 >nul
title Upload SotheaHotNews to GitHub
echo ========================================================
echo   SOTHEA HOT NEWS - UPLOADING CODE TO GITHUB...
echo ========================================================
echo.
cd /d "D:\AI_Project\News"
"C:\Program Files\Git\cmd\git.exe" add -A
"C:\Program Files\Git\cmd\git.exe" commit -m "Update SotheaHotNews: Pure Khmer TTS, Category tabs fix, and Khmera admin account"
"C:\Program Files\Git\cmd\git.exe" push -u origin main
echo.
if %errorlevel% equ 0 (
    echo ========================================================
    echo   [SUCCESS] Upload to GitHub Successful!
    echo ========================================================
) else (
    echo ========================================================
    echo   Please check your browser to Authorize / Sign In.
    echo ========================================================
)
echo.
pause
