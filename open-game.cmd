@echo off
cd /d "%~dp0"
if exist "muvluv-assistant.exe" (
    "muvluv-assistant.exe" browser %*
    exit /b
)
if not exist ".venv\Scripts\python.exe" (
    echo Project Python environment not found: .venv\Scripts\python.exe
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m muvluv_assistant browser %*
if errorlevel 1 pause
