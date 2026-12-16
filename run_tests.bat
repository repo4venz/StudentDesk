@echo off
title Student Desk tests
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" ( echo Start the portal once with start_portal.bat first. & pause & exit /b )
echo Running the test suite and dry run. Your real data is not touched.
".venv\Scripts\python.exe" tests\run_all.py --live
echo.
echo The report is in tests\test-report.md
pause
