@echo off
setlocal
set "OFFLINE="
if "%BE_CARGO_OFFLINE%"=="1" set "OFFLINE=--offline"
if "%BE_TARGET_DIR%"=="" set "BE_TARGET_DIR=%LOCALAPPDATA%\BetterExperience-EnemyHealthBalance-build"
cd /d "%~dp0"
cargo build --release %OFFLINE% --target x86_64-pc-windows-msvc --target-dir "%BE_TARGET_DIR%"
exit /b %errorlevel%
