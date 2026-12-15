@echo off
rem Student Desk: run as administrator (right-click > Run as administrator).
net session >nul 2>&1
if %errorlevel% neq 0 ( echo Please right-click upgrade_portal.bat and choose "Run as administrator". & pause & exit /b 1 )
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0upgrade_portal.ps1" %*
pause
