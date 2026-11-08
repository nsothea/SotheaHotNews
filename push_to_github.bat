@echo off
chcp 65001 >nul
echo ========================================================
echo   SOTHEA HOT NEWS - PUSH CODE TO GITHUB
echo ========================================================
echo.
"C:\Program Files\Git\cmd\git.exe" add .
set /p commit_msg="Enter commit message (or press Enter for auto update): "
if "%commit_msg%"=="" set commit_msg=Update website
"C:\Program Files\Git\cmd\git.exe" commit -m "%commit_msg%"
"C:\Program Files\Git\cmd\git.exe" push origin main
echo.
echo ========================================================
echo   Done! Render will auto-deploy your changes in ~1 min!
echo ========================================================
pause
