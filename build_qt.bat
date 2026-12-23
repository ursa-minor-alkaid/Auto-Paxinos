@echo off
setlocal
cd /d "%~dp0"

REM ============================================================================
REM  THIS IS THE PACKAGING SCRIPT: running it will actually build the app.
REM  It produces an onedir bundle via PyInstaller (see PaxinosMeasure_qt.spec).
REM  Do NOT invoke pyinstaller.exe directly: in this environment it produces no
REM  output and exits with code 1. Always use "python -m PyInstaller".
REM ============================================================================

set "PY=%~dp0build_env\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

echo [PaxinosMeasure] Building with: "%PY%"
"%PY%" -m PyInstaller --noconfirm PaxinosMeasure_qt.spec
if errorlevel 1 (
  echo.
  echo [PaxinosMeasure] Build FAILED. See the messages above.
  pause
  endlocal & exit /b 1
)

echo.
echo [PaxinosMeasure] Build succeeded.
echo   EXE: %~dp0dist\PaxinosMeasure\PaxinosMeasure.exe
echo   PDF: copied next to the exe at %~dp0dist\PaxinosMeasure\resources\
echo The exe is NOT launched automatically; run it manually to test.
pause
endlocal
