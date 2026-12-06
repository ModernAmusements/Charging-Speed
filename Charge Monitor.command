#!/bin/zsh
# Double-click this file in Finder to open the live charge dashboard.
cd "$(dirname "$0")" || exit 1
./charge.py
echo
read -k 1 "?Press any key to close..."
