@echo off
rem Run Ghost Chat with a console window (shows errors). Normal start: the "Ghost Chat" shortcut.
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" overlay.py
echo.
echo Exit code: %errorlevel%
pause
