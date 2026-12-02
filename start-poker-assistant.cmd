@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Poker Assistant needs a Python 3.11 virtual environment in .venv.
    echo See "Windows table assistant" in readme.rst for setup instructions.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m poker.app
if errorlevel 1 (
    echo Poker Assistant stopped with an error.
    pause
)
