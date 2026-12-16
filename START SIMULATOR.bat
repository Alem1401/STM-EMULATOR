@echo off
rem STM32 Simulator (STM32F401CCU6 Blackpill) - double-click to start. Close this window to stop.
cd /d "%~dp0"
title STM32 Simulator - close this window to stop
where python >nul 2>nul || (echo Python is not installed. Get it from https://www.python.org/downloads/ ^(tick "Add python to PATH"^) & pause & exit /b)
python gui\server.py %*
if errorlevel 1 pause
