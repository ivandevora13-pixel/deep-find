@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating a local Python environment...
    python -m venv .venv
    if errorlevel 1 goto :fail
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto :fail
)

".venv\Scripts\python.exe" app.py
goto :eof

:fail
echo.
echo Setup failed. Install Python 3.10+ from python.org, make sure "python" works in a terminal, then run this file again.
pause
