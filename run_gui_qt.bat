@echo off
setlocal
cd /d "%~dp0"

set "PY=%~dp0build_env\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" "%~dp0paxinos_gui_qt.py"
if errorlevel 1 (
  echo.
  echo GUI exited with an error. See the message above.
  pause
)
endlocal
