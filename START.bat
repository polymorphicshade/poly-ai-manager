@echo off
rem Launches the hub. Extra arguments are passed to "poly-ai-manager serve".
cd /d "%~dp0"

if not exist ".venv\Scripts\activate.bat" (
    echo Virtual environment not found at .venv. See README.md for setup.
    pause
    exit /b 1
)

call ".venv\Scripts\activate.bat"
poly-ai-manager serve --port 8080 %*
pause
