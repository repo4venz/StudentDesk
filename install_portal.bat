@echo off
rem Student Desk: run as administrator (right-click > Run as administrator).
net session >nul 2>&1
if %errorlevel% neq 0 ( echo Please right-click install_portal.bat and choose "Run as administrator". & pause & exit /b 1 )
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_portal.ps1" %*
pause
