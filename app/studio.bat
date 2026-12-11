@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\pythonw.exe" (
  echo install.bat 을 먼저 실행해 주세요.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m firstcall studio
