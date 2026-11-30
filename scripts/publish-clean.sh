#!/usr/bin/env bash
# Publishes a clean snapshot of the workspace repo's main branch to the jury repo.
# Run by B (App lead) at every sync, from a clone of the workspace repo:
#   bash scripts/publish-clean.sh "Gate 1: question flows from UI to local model"
#
# - Takes origin/main exactly as pushed (never your uncommitted or lane-branch work).
# - Leaves out everything listed in .publishignore (team notes, agent files, experiments).
# - Uses README.public.md as the jury repo's README.md.
# - Makes one commit in the jury repo with your message and pushes it.
# Set the jury repo once:  git config hackathon.cleanRemote https://github.com/<you>/<clean-repo>.git
set -euo pipefail

MSG="${1:-}"
[ -n "$MSG" ] || { echo "Usage: bash scripts/publish-clean.sh \"<commit message for the jury repo>\""; exit 1; }

ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"
CLEAN_REMOTE="$(git config --get hackathon.cleanRemote || true)"
[ -n "$CLEAN_REMOTE" ] || { echo "Set the jury repo first: git config hackathon.cleanRemote <url>"; exit 1; }

GITDIR="$(git rev-parse --absolute-git-dir)"
WORK="$GITDIR/publish-clean"; EXPORT="$WORK/export"; CLEAN="$WORK/clean"
rm -rf "$EXPORT"; mkdir -p "$EXPORT"

echo "1/4 Fetching workspace main..."
git fetch --quiet origin main
SRC_SHA=$(git rev-parse --short origin/main)

echo "2/4 Exporting origin/main ($SRC_SHA)..."
git archive origin/main | tar -x -C "$EXPORT"
[ -f "$EXPORT/.publishignore" ] || { echo "Missing .publishignore on main"; exit 1; }
rm -f "$WORK/README.public.md"
[ -f "$EXPORT/README.public.md" ] && mv "$EXPORT/README.public.md" "$WORK/README.public.md"

echo "3/4 Updating the jury repo without internal files..."
if [ -d "$CLEAN/.git" ]; then
  git -C "$CLEAN" fetch --quiet origin
  git -C "$CLEAN" reset --quiet --hard "origin/main" 2>/dev/null || true
else
  rm -rf "$CLEAN"; git clone --quiet "$CLEAN_REMOTE" "$CLEAN"
  git -C "$CLEAN" checkout --quiet -B main
fi
# Plain git + cp, no rsync, so this also runs in Git Bash on Windows.
# .publishignore becomes the jury clone's private exclude list, so git never stages those paths.
mkdir -p "$CLEAN/.git/info"; cp "$EXPORT/.publishignore" "$CLEAN/.git/info/exclude"
find "$CLEAN" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
cp -R "$EXPORT/." "$CLEAN/"

cd "$CLEAN"
git rm -r -q --cached --ignore-unmatch . >/dev/null
git add -A
if [ -f "$WORK/README.public.md" ]; then cp "$WORK/README.public.md" README.md; git add -f README.md; fi

# Safety net: refuse to publish anything that looks like a secret (checked on exactly what would be committed).
SECRET_RE='(sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|hf_[A-Za-z0-9]{30,}|gh[pousr]_[A-Za-z0-9]{36}|xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY)'
SECRET_FILES=$(git ls-files | grep -E '(^|/)(\.env[^/]*|[^/]*\.(pem|key|p12)|id_rsa[^/]*|id_ed25519[^/]*)$' || true)
SECRET_HITS=$(git ls-files -z | xargs -0 grep -IlE "$SECRET_RE" -- 2>/dev/null || true)
if [ -n "$SECRET_FILES$SECRET_HITS" ]; then
  echo "Stopped: these look like secrets. Remove them from main, then publish again:"
  printf '%s\n%s\n' "$SECRET_FILES" "$SECRET_HITS" | grep . | sort -u | sed 's/^/  /'
  if git rev-parse -q --verify HEAD >/dev/null; then git reset -q --hard HEAD; else git read-tree --empty; fi
  exit 1
fi

if git diff --cached --quiet; then
  echo "Nothing changed since the last publish."; exit 0
fi
echo "Files going to the jury repo:"
git diff --cached --stat | tail -20 | sed 's/^/  /'
git commit --quiet -m "$MSG"

echo "4/4 Pushing..."
git push --quiet -u origin main
echo "Published workspace $SRC_SHA to the jury repo: $MSG"
