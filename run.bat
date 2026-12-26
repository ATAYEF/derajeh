@echo off
chcp 65001 >nul
title CustomerManagement - ربات بله + پنل مدیریت
cd /d "%~dp0"

REM ---------- دکمه اجرای برنامه (دابل‌کلیک) ----------
echo ============================================================
echo   مدیریت مشتریان - در حال اجرا...
echo   پنل مدیریت: http://localhost:8000/
echo   برای توقف: پنجره را ببندید یا Ctrl+C بزنید
echo ============================================================
echo.

REM پیدا کردن پایتون (py یا python)
where py >nul 2>nul
if %errorlevel%==0 (
    set PYCMD=py -3
) else (
    set PYCMD=python
)

REM نصب پیش‌نیازها فقط در صورت نبود آن‌ها
%PYCMD% -c "import fastapi, uvicorn, openpyxl, requests" >nul 2>nul
if not %errorlevel%==0 (
    echo پیش‌نیازها نصب نمی‌شوند... چند لحظه صبر کنید.
    %PYCMD% -m pip install -r requirements.txt --quiet
    echo.
)

%PYCMD% run.py
if errorlevel 1 pause
