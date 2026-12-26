@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if errorlevel 1 goto build_failed

title CustomerManagement one-folder Windows builder
where py.exe >nul 2>nul
if not errorlevel 1 (
  py -3 build_one_dir.py
) else (
  where python.exe >nul 2>nul
  if errorlevel 1 (
    echo Python 3 is required on the build computer only.
    goto build_failed
  )
  python build_one_dir.py
)
if errorlevel 1 goto build_failed

echo.
echo Build completed. See dist\CustomerManagement and dist\CustomerManagement.zip
echo The target Windows computer does not need Python installed.
echo Run CustomerManagement\CustomerManagement.exe after extracting the ZIP.
pause
exit /b 0

:build_failed
echo.
echo Build failed. Check the error messages above.
pause
exit /b 1
