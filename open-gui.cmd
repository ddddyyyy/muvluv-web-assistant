@echo off
cd /d "%~dp0"
if exist "muvluv-assistant-gui.exe" (
    "muvluv-assistant-gui.exe"
    exit /b
)
if not exist ".venv\Scripts\python.exe" (
    echo Project Python environment not found: .venv\Scripts\python.exe
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -c "import PySide6.QtWidgets" >nul 2>&1
if errorlevel 1 (
    echo GUI dependencies missing. Run:
    echo .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m muvluv_assistant.gui
    exit /b
)
".venv\Scripts\python.exe" -m muvluv_assistant.gui
if errorlevel 1 pause
