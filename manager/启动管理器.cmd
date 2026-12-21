@echo off
chcp 65001 >nul
cd /d "%~dp0"
uv run er-mod-manager gui
if errorlevel 1 pause
