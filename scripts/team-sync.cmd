@echo off
rem Windows: runs scripts/team-sync.sh with Git Bash (installed with Git for Windows).
set "GITBASH=%ProgramFiles%\Git\bin\bash.exe"
if not exist "%GITBASH%" (echo Install Git for Windows from https://git-scm.com/download/win first & exit /b 1)
"%GITBASH%" "%~dp0team-sync.sh" %*
