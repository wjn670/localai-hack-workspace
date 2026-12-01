@echo off
cd /d "%~dp0"
python backend\label.py %*
pause
