#!/usr/bin/env bash
# Sends data/labels.csv and data/labels.json (saved by the labeler) to GitHub on your current branch.
# Mac: double-click this file. Linux/Git Bash: bash frontend/labeler/push-labels.command
cd "$(dirname "$0")/../.." || exit 1
branch=$(git rev-parse --abbrev-ref HEAD)
echo "Branch: $branch"
if [ ! -f data/labels.csv ]; then echo "data/labels.csv not found. Connect the data folder in the labeler first."; read -rp "Press Enter to close"; exit 1; fi
git add data/labels.csv data/labels.json 2>/dev/null
if git diff --cached --quiet; then
  echo "Nothing new to send (labels are already on GitHub)."
else
  git commit -m "D: labels update" -- data/labels.csv data/labels.json || { read -rp "Commit failed. Press Enter to close"; exit 1; }
fi
git push origin "$branch" && echo "Done: labels are on GitHub (branch $branch)." || echo "Push failed. Run 'git pull --rebase' and try again, or ask the team."
read -rp "Press Enter to close"
