#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1
git pull -q --rebase --autostash
python3 backend/label.py "$@"
read -r -p "Press Enter to close. "
