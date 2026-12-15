@echo off
rem Student Desk: roll back to a saved program version. Right-click > Run as administrator.
net session >nul 2>&1
if %errorlevel% neq 0 ( echo Please right-click rollback_portal.bat and choose "Run as administrator". & pause & exit /b 1 )
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0rollback_portal.ps1" %*
pause
