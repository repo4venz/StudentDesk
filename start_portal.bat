@echo off
title Study portal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" ( echo The portal isn't installed yet: right-click install_portal.bat and choose "Run as administrator". & pause & exit /b 1 )
rem Already running (from here or the background task for all users)? Then just show the addresses.
".venv\Scripts\python.exe" manage.py server-status >nul 2>&1
if %errorlevel%==0 goto banner
rem Start the portal in the background, without a window, so closing a window can't stop it by accident.
start "" ".venv\Scripts\pythonw.exe" run.py --background
:banner
".venv\Scripts\python.exe" run.py --banner --seconds 90
exit /b 0
