@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title CustomerManagement

if exist "CustomerManagement.exe" (
  start "CustomerManagement" /D "%~dp0" "CustomerManagement.exe"
  exit /b 0
)

if exist "dist\CustomerManagement\CustomerManagement.exe" (
  start "CustomerManagement" /D "%~dp0dist\CustomerManagement" "CustomerManagement.exe"
  exit /b 0
)

where py.exe >nul 2>nul
if not errorlevel 1 (
  start "CustomerManagement" /D "%~dp0" py.exe -3 run.py
) else (
  where python.exe >nul 2>nul
  if errorlevel 1 (
    echo CustomerManagement.exe or Python 3 was not found.
    pause
    exit /b 1
  )
  start "CustomerManagement" /D "%~dp0" python.exe run.py
)
exit /b 0
