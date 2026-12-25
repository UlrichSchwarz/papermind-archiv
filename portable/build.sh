#!/bin/bash
# Builds a complete program folder. Used by install.sh and by the update, always from the
# release that is being installed. TARGET must not exist yet. Usage: build.sh TARGET [--offline]
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
target=$1
offline=${2:-}
[[ $# -le 2 && ! -e "$target" && ( -z "$offline" || "$offline" == --offline ) ]] || exit 2
if [[ -z "$offline" ]]; then
  (
  umask 022
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 python3-venv ca-certificates tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng bubblewrap ghostscript poppler-utils libjpeg62-turbo
  )
fi
mkdir -p "$target/portable"
cp -R archiv pyproject.toml uv.lock papermind.py "$target/"
for file in portable/*; do
  [[ ! -f "$file" || "$file" == portable/test_* ]] || cp "$file" "$target/portable/"
done
if [[ -n "$offline" ]]; then cp -R portable/packages "$target/portable/"; fi
cd "$target"
if [[ -z "$offline" ]]; then
  tools=$(mktemp -d /var/tmp/papermind-tools.XXXXXXXXXX)
  trap 'rm -rf -- "$tools"' EXIT
  python3 -m venv "$tools"
  "$tools/bin/python" -m pip install --disable-pip-version-check 'uv==0.13.0'
  export UV="$tools/bin/uv"
fi
export UV_LINK_MODE=copy
"${UV:-uv}" venv --relocatable --no-python-downloads --python /usr/bin/python3 .venv
bash portable/install-linux.sh $offline
python3 portable/modules.py $offline
.venv/bin/python -B -c 'from portable.setup import setup; import archiv.web'
chown -R root:root .
chmod -R u+rwX,go+rX,go-w .
