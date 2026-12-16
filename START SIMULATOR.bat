@echo off
rem STM32 Simulator (STM32F401CCU6 Blackpill) - double-click to start. Close this window to stop.
cd /d "%~dp0"
title STM32 Simulator - close this window to stop
if not exist "gui\server.py" (
  echo.
  echo  ============================================================================
  echo   The simulator files were not found next to this .bat file.
  echo.
  echo   You probably started it from INSIDE the ZIP file ^(WinRAR / 7-Zip / Explorer^).
  echo   Please EXTRACT the whole ZIP first:
  echo     right-click the ZIP ^> "Extract All..."  ^(or WinRAR: "Extract to STM-EMULATOR-main\"^)
  echo   then open the extracted folder and double-click START SIMULATOR.bat there.
  echo.
  echo   Niste raspakovali ZIP. Desni klik na ZIP ^> "Extract All..." ^(WinRAR: "Extract to..."^),
  echo   pa pokrenite START SIMULATOR.bat iz raspakovanog foldera.
  echo  ============================================================================
  echo.
  pause
  exit /b 1
)
where python >nul 2>nul || (echo Python is not installed. Get it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^) & pause & exit /b)
python gui\server.py %*
if errorlevel 1 pause
