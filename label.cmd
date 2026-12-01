@echo off
cd /d "%~dp0"
set PY=python
python --version >nul 2>&1 || set PY=py
%PY% --version >nul 2>&1 || (echo Python is missing: install it from python.org, then start this again. & pause & exit /b 1)
git pull -q --rebase --autostash
%PY% backend\label.py %*
pause
