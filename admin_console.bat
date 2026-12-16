@echo off
net session >nul 2>&1
if %errorlevel% neq 0 ( echo Please right-click this file and choose "Run as administrator". & pause & exit /b 1 )
title Student Desk admin console
cd /d "%~dp0"
echo Student Desk admin console. Examples:
echo   python manage.py status
echo   python manage.py unban-all
echo   python manage.py unlock parent
echo   python manage.py verify-logs
echo.
cmd /k ".venv\Scripts\activate.bat"
