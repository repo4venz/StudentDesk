@echo off
rem Student Desk: start the portal at boot for every Windows user. Right-click > Run as administrator.
net session >nul 2>&1
if %errorlevel% neq 0 ( echo Please right-click install_autostart.bat and choose "Run as administrator". & pause & exit /b 1 )
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_autostart.ps1"
pause
