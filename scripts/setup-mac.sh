#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
command -v uv >/dev/null || { echo "Bitte uv installieren.";exit 1; }
command -v tesseract >/dev/null || { echo "Bitte Tesseract installieren.";exit 1; }
uv sync --frozen --no-dev --inexact
dest=.runtime/tessdata
mkdir -p "$dest"
source_dir="$(brew --prefix)/share/tessdata"
for name in eng.traineddata osd.traineddata configs tessconfigs; do
    test -e "$dest/$name" || ln -s "$source_dir/$name" "$dest/$name"
done
if [[ ! -f "$dest/deu.traineddata" ]]; then
    curl -fsSL --max-time 120 https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/deu.traineddata -o "$dest/deu.part"
    echo "19d219bbb6672c869d20a9636c6816a81eb9a71796cb93ebe0cb1530e2cdb22d  $dest/deu.part" | shasum -a 256 -c -
    mv "$dest/deu.part" "$dest/deu.traineddata"
fi
