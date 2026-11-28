@echo off
setlocal
py -3.12 -c "pass" >nul 2>&1
if not errorlevel 1 (
    py -3.12 "%~dp0scripts\launch_release.py" %*
) else (
    python -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>&1
    if errorlevel 1 (
        echo Install 64-bit Python 3.12 before starting NetSense AI. 1>&2
        if "%~1"=="" pause
        exit /b 1
    )
    python "%~dp0scripts\launch_release.py" %*
)
set "result=%errorlevel%"
if not "%result%"=="0" if "%~1"=="" pause
exit /b %result%
