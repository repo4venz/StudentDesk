@echo off
title Stop the study portal
cd /d "%~dp0"
rem Stops the portal started by start_portal.bat (it asks you to confirm first).
".venv\Scripts\python.exe" manage.py stop-server
pause
