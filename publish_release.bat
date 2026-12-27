@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if errorlevel 1 goto failed

call build_exe.bat
if errorlevel 1 goto failed

where py.exe >nul 2>nul
if not errorlevel 1 (
    py -3 scripts\git_publish.py %*
) else (
    python scripts\git_publish.py %*
)
if errorlevel 1 goto failed

echo Release build, commit, push, and remote verification completed.
exit /b 0

:failed
echo Release pipeline failed.
exit /b 1
