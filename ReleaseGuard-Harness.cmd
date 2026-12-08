@echo off
setlocal DisableDelayedExpansion
if not "%~1"=="" goto commandline
where pythonw.exe >nul 2>&1
if errorlevel 1 (
    echo ReleaseGuard requires Python 3.11 or later on PATH.
    pause
    exit /b 1
)
start "" pythonw.exe "%~dp0desktop\launch.py"
exit /b

:commandline
python.exe "%~dp0desktop\launch.py" %*
exit /b %errorlevel%
