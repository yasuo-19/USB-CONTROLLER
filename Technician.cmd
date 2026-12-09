@echo off
cd /d "%~dp0"
py -3 desk.py --technician
if errorlevel 1 pause
