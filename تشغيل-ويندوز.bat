@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if exist "%~dp0python\python.exe" (
  "%~dp0python\python.exe" "%~dp0app.py"
) else (
  python "%~dp0app.py"
)
if errorlevel 1 pause
