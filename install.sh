#!/bin/bash
# Run from a trusted checkout on the workstation, or within a fresh Debian 13 LXC.
# With --update it brings an existing installation to the version of this checkout.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
update=
if [[ ${1:-} == --update ]]; then update=--update; shift; fi
if [[ $# == 1 && $1 != --offline ]]; then
  [[ "$1" =~ ^[a-zA-Z0-9_][@a-zA-Z0-9._-]*$ ]] || exit 2
  target=$1
  work=$(ssh "$target" 'set -e; test "$(id -u)" = 0; umask 077; mktemp -d /var/tmp/papermind.XXXXXXXXXX')
  [[ "$work" =~ ^/var/tmp/papermind\.[a-zA-Z0-9]{10}$ ]] || exit 1
  git archive HEAD -- install.sh pyproject.toml uv.lock archiv portable papermind.py | ssh "$target" "tar -xf - -C '$work'"
  ssh -t "$target" "cd '$work' && bash install.sh $update"
  [[ -z "$update" ]] || exit 0
  echo "Verbindung zum Dashboard öffnen"
  echo "ssh -N -L 127.0.0.1:8741:127.0.0.1:8741 $target"
  echo "Dann http://127.0.0.1:8741 im Browser aufrufen."
  exit
fi
[[ $# -le 1 && $(id -u) == 0 ]] || { echo "Als root im LXC ausführen oder ein SSH-Ziel angeben."; exit 1; }
. /etc/os-release
[[ $ID == debian && $VERSION_ID == 13 && -d /run/systemd/system ]] || { echo "Debian 13 mit systemd erforderlich."; exit 1; }
if [[ -n "$update" ]]; then
  exec /usr/bin/python3 -IB portable/update.py ordner "$PWD" "$@"
fi
app=/opt/papermind-lxc
base=/var/lib/papermind-lxc
unit=/etc/systemd/system/papermind.service
user=papermind-app
for dest in "$app" "$base" "$unit" /etc/papermind-mail.key /etc/systemd/system/papermind-mail.{service,timer} /var/lib/papermind-update /usr/local/sbin/papermind-update; do
  [[ ! -e "$dest" && ! -L "$dest" ]] || { echo "$dest ist bereits vorhanden. Entweder ist Papermind schon installiert, oder eine frühere Installation wurde abgebrochen. Zum Aktualisieren den Zusatz --update verwenden. Vor dem Entfernen prüfen, ob in $base Dokumente liegen."; exit 1; }
done
if id "$user" >/dev/null 2>&1 || systemctl cat papermind.service >/dev/null 2>&1; then
  echo "Dienst oder Konto bereits vorhanden. Abbruch."; exit 1
fi
stage=$(mktemp -d /opt/.papermind.XXXXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
bash portable/build.sh "$stage/app" "$@"
python3 - <<'PY'
import socket
with socket.socket() as test:
    test.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    test.bind(("127.0.0.1",8741))
PY
cd "$stage/app"
echo "Passwort für den Einrichtungsassistenten wählen (mindestens 12 Zeichen)."
PAPERMIND_ROOT="$stage" .venv/bin/python -B -m portable.setup init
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
install -m644 portable/papermind-mail.{service,timer} /etc/systemd/system/
systemctl daemon-reload
/usr/bin/python3 -IB portable/update.py einrichten "$@"
systemctl enable --now papermind.service papermind-mail.timer
[[ ${1:-} == --offline ]] || systemctl start --no-block papermind-update.service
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
