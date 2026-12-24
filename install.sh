#!/bin/bash
# Run from a trusted checkout on the workstation, or within a fresh Debian 13 LXC.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ $# == 1 && $1 != --offline ]]; then
  [[ "$1" =~ ^[a-zA-Z0-9_][@a-zA-Z0-9._-]*$ ]] || exit 2
  target=$1
  work=$(ssh "$target" 'set -e; test "$(id -u)" = 0; umask 077; mktemp -d /var/tmp/papermind.XXXXXXXXXX')
  [[ "$work" =~ ^/var/tmp/papermind\.[a-zA-Z0-9]{10}$ ]] || exit 1
  git archive HEAD -- install.sh pyproject.toml uv.lock archiv portable papermind.py | ssh "$target" "tar -xf - -C '$work'"
  ssh -t "$target" "cd '$work' && bash install.sh"
  echo "Verbindung zum Dashboard öffnen"
  echo "ssh -N -L 127.0.0.1:8741:127.0.0.1:8741 $target"
  echo "Dann http://127.0.0.1:8741 im Browser aufrufen."
  exit
fi
[[ $# -le 1 && $(id -u) == 0 ]] || { echo "Als root im LXC ausführen oder ein SSH-Ziel angeben."; exit 1; }
. /etc/os-release
[[ $ID == debian && $VERSION_ID == 13 && -d /run/systemd/system ]] || { echo "Debian 13 mit systemd erforderlich."; exit 1; }
app=/opt/papermind-lxc
base=/var/lib/papermind-lxc
unit=/etc/systemd/system/papermind.service
user=papermind-app
for dest in "$app" "$base" "$unit" /etc/papermind-mail.key /etc/systemd/system/papermind-mail.{service,timer}; do
  [[ ! -e "$dest" && ! -L "$dest" ]] || { echo "$dest ist bereits vorhanden. Entweder ist Papermind schon installiert, oder eine frühere Installation wurde abgebrochen. Vor dem Entfernen prüfen, ob in $base Dokumente liegen."; exit 1; }
done
if id "$user" >/dev/null 2>&1 || systemctl cat papermind.service >/dev/null 2>&1; then
  echo "Dienst oder Konto bereits vorhanden. Abbruch."; exit 1
fi
if [[ ${1:-} != --offline ]]; then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 python3-venv ca-certificates tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng bubblewrap ghostscript poppler-utils libjpeg62-turbo
fi
python3 - <<'PY'
import socket
with socket.socket() as test:
    test.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    test.bind(("127.0.0.1",8741))
PY
stage=$(mktemp -d /opt/.papermind.XXXXXXXXXX)
trap 'python3 -c "import shutil,sys;shutil.rmtree(sys.argv[1])" "$stage"' EXIT
mkdir "$stage/app"
mkdir "$stage/app/portable"
cp -R archiv pyproject.toml uv.lock papermind.py "$stage/app/"
cp portable/{install-linux.sh,modules.json,modules.py,setup.py,setup.css,setup.js,setup.html,papermind.service} "$stage/app/portable/"
if [[ ${1:-} == --offline ]]; then cp -R portable/packages "$stage/app/portable/"; fi
cd "$stage/app"
if [[ ${1:-} != --offline ]]; then
  python3 -m venv "$stage/tools"
  "$stage/tools/bin/python" -m pip install --disable-pip-version-check 'uv==0.13.0'
  export UV="$stage/tools/bin/uv"
fi
export UV_LINK_MODE=copy
"${UV:-uv}" venv --relocatable --no-python-downloads --python /usr/bin/python3 .venv
bash portable/install-linux.sh "$@"
python3 portable/modules.py "$@"
.venv/bin/python -B -c 'from portable.setup import setup; import archiv.web'
echo "Passwort für den Einrichtungsassistenten wählen (mindestens 12 Zeichen)."
PAPERMIND_ROOT="$stage" .venv/bin/python -B -m portable.setup init
chown -R root:root "$stage/app"
chmod -R u+rwX,go+rX,go-w "$stage/app"
mv "$stage/app" "$app"
cd "$app"
useradd --system --no-create-home --home-dir "$base" --shell /usr/sbin/nologin --user-group "$user"
install -d -m700 -o "$user" -g "$user" "$base"
install -m600 -o "$user" -g "$user" "$stage/setup.hash" "$base/setup.hash"
install -m644 portable/papermind.service "$unit"
install -d -m700 -o "$user" -g "$user" "$base/mail"
PAPERMIND_MAIL="$base/mail" CREDENTIALS_DIRECTORY="$stage" .venv/bin/python -B - <<'PY'
import os
from pathlib import Path
from cryptography.fernet import Fernet
from archiv.mail import write_accounts
with Path("/etc/papermind-mail.key").open("xb") as key:
    key.write(Fernet.generate_key())
(Path(os.environ["CREDENTIALS_DIRECTORY"]) / "mail.key").symlink_to("/etc/papermind-mail.key")
write_accounts({})
PY
chown "$user:$user" "$base/mail/accounts.enc"
cat >/etc/systemd/system/papermind-mail.service <<EOF
[Unit]
Description=Papermind IMAP
ConditionPathExists=$base/data/archiv.sqlite
After=network-online.target papermind.service
[Service]
Type=oneshot
User=$user
Group=$user
WorkingDirectory=$app
Environment=ARCHIV_HOME=$base/data
Environment=PAPERMIND_MAIL=$base/mail
LoadCredential=mail.key:/etc/papermind-mail.key
ExecStart=$app/.venv/bin/python -B -m archiv.mail
TimeoutStartSec=15min
LimitCORE=0
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=$base/data
EOF
cat >/etc/systemd/system/papermind-mail.timer <<'EOF'
[Unit]
Description=Papermind Postfachabruf
[Timer]
OnCalendar=*:0/5
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now papermind.service papermind-mail.timer
for i in {1..30}; do
  if python3 -c 'import socket; socket.create_connection(("127.0.0.1",8741),1).close()' 2>/dev/null; then
    echo "Papermind bereit. Einrichtung über den lokalen SSH-Tunnel öffnen."
    [[ -x /usr/bin/libreoffice ]] || echo "Optional: Für die Vorschau von Office-Dateien LibreOffice installieren."
    command -v heif-convert >/dev/null || echo "Optional: Für HEIC-Fotos heif-convert installieren."
    exit 0
  fi
  sleep 1
done
echo "Dienststart prüfen. Bestehende Daten bleiben erhalten."
exit 1
