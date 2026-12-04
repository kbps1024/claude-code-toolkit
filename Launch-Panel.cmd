@echo off
where pythonw.exe >nul 2>&1
if errorlevel 1 (
  echo Python 3 with tkinter is required. See README.md.
  pause
  exit /b 1
)
start "" pythonw.exe "%~dp0Claude-Code-Panel.pyw"
