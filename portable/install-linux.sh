#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
for tool in tesseract bwrap gs pdftotext; do command -v "$tool" >/dev/null; done
options=()
case "${1:-}" in
  --offline) options+=(--offline --no-python-downloads) ;;
  "") ;;
  *) exit 2 ;;
esac
# The sandbox starts a new interpreter for every document and cannot store compiled files itself.
"${UV:-uv}" sync --frozen --no-dev --compile-bytecode --python "${PYTHON:-/usr/bin/python3}" "${options[@]}"
.venv/bin/python -B papermind.py --help >/dev/null
echo "Papermind installiert."
