#!/bin/bash
# Runs every test. The backend test leaves a menu file with our entry for the UI test to read
# with Omarchy's own menu parser.
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(python3 tests/backend_test.py)
echo "$out" | grep -v '^MENU_FILE_FOR_NODE '
menu=$(echo "$out" | sed -n 's/^MENU_FILE_FOR_NODE //p')
PREFLIGHT_MENU_FILE="$menu" node tests/model_test.js
