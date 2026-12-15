@echo off
rem Student Desk: switch on GOD MODE for a short time. Right-click this file > Run as administrator.
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo God mode can only be switched on as administrator: right-click godmode.bat and choose "Run as administrator".
  pause
  exit /b 1
)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" ( echo Start the portal once with start_portal.bat first. & pause & exit /b 1 )
set MINUTES=%1
if "%MINUTES%"=="" set MINUTES=20
".venv\Scripts\python.exe" manage.py god-mode %MINUTES%
pause
