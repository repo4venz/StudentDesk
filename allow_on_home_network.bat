@echo off
net session >nul 2>&1
if %errorlevel% neq 0 ( echo Please right-click this file and choose "Run as administrator". & pause & exit /b 1 )
rem Run this ONCE as administrator (right-click > Run as administrator).
rem It lets phones and tablets on your home Wi-Fi reach the portal on port 5000.
netsh advfirewall firewall add rule name="Study portal (port 5000)" dir=in action=allow protocol=TCP localport=5000 profile=private
echo.
echo Done. Make sure your home Wi-Fi is set to "Private network" in Windows settings.
pause
