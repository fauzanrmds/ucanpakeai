@echo off
cd /d "%~dp0backend"
python server.py --port 18770 --admin-port 18771
if errorlevel 1 pause
