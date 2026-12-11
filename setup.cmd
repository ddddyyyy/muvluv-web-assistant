@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3.12 -m venv .venv
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
git submodule update --init --recursive
if errorlevel 1 exit /b 1
echo Setup complete. Run open-gui.cmd. Google Chrome must be installed.
pause
