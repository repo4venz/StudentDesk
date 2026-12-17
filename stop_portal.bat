@echo off
title Stop the study portal
cd /d "%~dp0"
rem Stops the portal started by start_portal.bat, or (run as administrator) the background task's (it asks you to confirm first).
".venv\Scripts\python.exe" manage.py stop-server
pause
