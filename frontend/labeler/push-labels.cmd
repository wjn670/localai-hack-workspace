@echo off
rem Sends data\labels.csv and data\labels.json (saved by the labeler) to GitHub on your current branch.
rem Windows: double-click this file (Git for Windows must be installed).
cd /d "%~dp0..\.."
for /f %%b in ('git rev-parse --abbrev-ref HEAD') do set BRANCH=%%b
echo Branch: %BRANCH%
if not exist data\labels.csv (
  echo data\labels.csv not found. Connect the data folder in the labeler first.
  pause
  exit /b 1
)
git add data/labels.csv data/labels.json
git diff --cached --quiet
if %errorlevel%==0 (
  echo Nothing new to send. Labels are already on GitHub.
) else (
  git commit -m "D: labels update" -- data/labels.csv data/labels.json
)
git push origin %BRANCH% && echo Done: labels are on GitHub. || echo Push failed. Run "git pull --rebase" and try again, or ask the team.
pause
