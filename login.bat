@echo off
rem One-time sign-in to your Claude account (subscription) for the Claude Code engine.
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" claude_link.py login
pause
