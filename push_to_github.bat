@echo off
chcp 65001 >nul
title CustomerManagement - انتشار تغییرات در GitHub
cd /d "%~dp0"

REM ---------- انتشار فقط فایل‌های تغییرکرده در GitHub ----------
REM نمونه: push_to_github.bat -m "پیام کامیت"

where py >nul 2>nul
if %errorlevel%==0 (
    set PYCMD=py -3
) else (
    set PYCMD=python
)

%PYCMD% scripts\git_publish.py %*
echo.
pause
