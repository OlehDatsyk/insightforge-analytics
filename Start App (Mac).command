#!/bin/bash
cd "$(dirname "$0")" || exit 1

for candidate in python3 python3.14 python3.13 python3.12; do
  if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
    "$candidate" scripts/start.py && exit 0
    echo
    [ -t 0 ] && read -r -p "Press Return to close."
    exit 1
  fi
done

echo "Python 3.12 or newer is not installed. Get it from https://www.python.org/downloads/, then start this file again."
[ -t 0 ] && read -r -p "Press Return to close."
exit 1
