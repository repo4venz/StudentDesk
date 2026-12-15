@echo off
rem Student Desk: uninstall and PURGE all data. Right-click > Run as administrator.
net session >nul 2>&1
if %errorlevel% neq 0 ( echo Please right-click uninstall_portal.bat and choose "Run as administrator". & pause & exit /b 1 )
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall_portal.ps1"
pause
