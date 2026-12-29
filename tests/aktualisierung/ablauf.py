"""Runs as root inside a throwaway Debian 13 with systemd, started by the workflow.

Installs the previous release with its own installer, updates it to this checkout and then breaks
two further updates. Usage: ablauf.py OLD_CHECKOUT NEW_CHECKOUT
"""

import http.cookiejar
import json
import os
import pty
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

WEB = "http://127.0.0.1:8741"
PASSWORD = "nur-fuer-diesen-test"
APP = Path("/opt/papermind-lxc")
STATE = Path("/var/lib/papermind-update")
DB = "/var/lib/papermind-lxc/data/archiv.sqlite"


def need(ok, text):
    if not ok:
        sys.exit("FEHLER: " + text)
    print("ok:", text, flush=True)


def installer(folder, *args):
    """The installer asks for the password on a terminal."""
    pid, fd = pty.fork()
    if not pid:
        os.chdir(folder)
        os.execvp("bash", ["bash", "install.sh", *args])
    output = b""
    answered = 0
    while True:
        try:
            data = os.read(fd, 65536)
        except OSError:
            break
        if not data:
            break
        output += data
        prompts = output.count(b"Passwort: ") + output.count(b"Wiederholen: ")
        if prompts > answered:
            answered = prompts
            os.write(fd, PASSWORD.encode() + b"\n")
    code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    return code, output.decode(errors="replace")


def wait(test, text, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if test():
                return need(True, text)
        except (OSError, ValueError, IndexError, KeyError):
            pass
        time.sleep(0.5)
    need(False, text)


def ask(path, data=None, **headers):
    request = urllib.request.Request(WEB + path, data, {"Origin": WEB, **headers})
    with session.open(request, timeout=10) as r:
        return r.read().decode()


def login():
    global session
    session = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
    )
    fields = urllib.parse.urlencode({"username": "archiv", "password": PASSWORD}).encode()
    page = ask("/login", fields)
    return page.split('name="csrf" content="')[1].split('"')[0]


def documents():
    code = "import sqlite3,sys;print(sqlite3.connect(sys.argv[1]).execute('select count(*) from documents').fetchone()[0])"
    out = subprocess.check_output(
        ["runuser", "-u", "papermind-app", "--", "python3", "-c", code, DB], cwd="/"
    )
    return int(out)


def small_pdf():
    text = b"BT /F1 24 Tf 72 700 Td (Rechnung vom Scanner) Tj ET"
    parts = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        (
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R"
            b"/Resources<</Font<</F1 5 0 R>>>>>>"
        ),
        b"<</Length %d>>stream\n%s\nendstream" % (len(text), text),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    data, places = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (number, part)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return data + b"xref\n0 6\n0000000000 65535 f \n%strailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (table, len(data))  # fmt: skip


def choose_folder(csrf, path):
    """Returns the answer of the settings page, also when it refuses the folder."""
    headers = {"Origin": WEB, "X-CSRF": csrf, "Content-Type": "application/json"}
    body = json.dumps({"path": path, "apply": True}).encode()
    request = urllib.request.Request(WEB + "/portal/scanner/folder", body, headers, method="PUT")
    try:
        with session.open(request, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def running(v):
    return f"v{v}<" in urllib.request.urlopen(WEB + "/login", timeout=5).read().decode()


def active(unit):
    return subprocess.run(["systemctl", "is-active", "-q", unit], check=False).returncode == 0


def history():
    return json.loads((STATE / "status.json").read_text())["history"][0]


def broken(source, v, code):
    """A release that installs well but fails as soon as it is started as a service."""
    folder = Path("/root") / v
    shutil.copytree(source, folder)
    old = (folder / "archiv/templates/version.html").read_text().strip()
    for name in ("archiv/templates/version.html", "pyproject.toml", "uv.lock"):
        path = folder / name
        # Only the first one is ours. A package in uv.lock can have the same version number.
        text = path.read_text()
        own = text.index('name = "dokumentenarchiv"') if name == "uv.lock" else 0
        path.write_text(text[:own] + text[own:].replace(old, v, 1))
    path = folder / "portable/setup.py"
    path.write_text(path.read_text().replace("def main():\n", "def main():\n" + code, 1))
    return folder


def main(old, new):
    global session
    session = urllib.request.build_opener()
    before = (old / "archiv/templates/version.html").read_text().strip()
    after = (new / "archiv/templates/version.html").read_text().strip()
    code, output = installer(old)
    need(code == 0, f"{before} installiert\n" + ("" if code == 0 else output[-3000:]))
    key = json.loads(ask("/setup/login", PASSWORD.encode(), **{"X-Setup": "1"}))["session"]
    ask("/setup/new", b"", **{"X-Setup": "1", "X-Session": key})
    wait(lambda: running(before), "Archiv eingerichtet")
    csrf = login()
    body = b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\nBeleg\r\n--x--\r\n'
    ask(
        "/api/documents",
        body,
        **{"X-CSRF": csrf, "Content-Type": "multipart/form-data; boundary=x"},
    )
    need(documents() == 1, "Dokument gespeichert")

    code, output = installer(new)
    need(code == 1 and "--update" in output, "Installer überschreibt nichts und nennt den Weg")
    code, output = installer(new, "--update")
    log = STATE / "protokoll"
    need(
        code == 0,
        f"Aktualisiert auf {after}\n" + ("" if code == 0 else output + log.read_text()[-3000:]),
    )
    need(running(after) and documents() == 1, "Neue Version läuft, das Dokument ist noch da")
    need(active("papermind-mail.timer"), "Postfachabruf läuft wieder")
    need(active("papermind-update.path") and active("papermind-update.timer"), "Update-Dienst an")
    need((STATE / "vorher/archiv.sqlite").is_file(), "Sicherung der Datenbank liegt bereit")
    need(subprocess.run(["runuser", "-u", "papermind-app", "--", "ls", STATE / "vorher"],
        capture_output=True, cwd="/", check=False).returncode != 0, "Sicherung ist nur für root lesbar")  # fmt: skip

    damage = (
        "    import sqlite3\n"
        f"    with sqlite3.connect({DB!r}) as db:\n"
        "        db.execute('pragma foreign_keys=off')\n"
        "        db.execute('delete from documents')\n"
    )
    folder = broken(new, "98.0.0", damage + "    raise SystemExit(1)\n")
    started = time.monotonic()
    code, output = installer(folder, "--update")
    need(code == 1 and "Die vorherige läuft wieder" in output, "Defekte Version zurückgenommen")
    print(f"Dauer {time.monotonic() - started:.0f} s")
    need(running(after) and documents() == 1, "Vorherige Version und Datenbank sind zurück")
    need(history()["state"] == "rolled-back", "Dashboard erfährt davon")
    need(active("papermind-mail.timer"), "Postfachabruf läuft wieder")

    folder = broken(new, "99.0.0", damage + "    raise SystemExit(1)\n")
    process = subprocess.Popen(
        ["/usr/local/sbin/papermind-update", "ordner", folder], stdout=subprocess.DEVNULL
    )
    wait(lambda: history()["state"] == "installing" and documents() == 0, "Wechsel begonnen", 300)
    process.send_signal(signal.SIGKILL)
    process.wait()
    need((STATE / "vorher/transaction").exists(), "Mitten im Wechsel abgebrochen")
    subprocess.run(["systemctl", "stop", "papermind.service"], check=True)
    subprocess.run(["systemctl", "start", "papermind-update-recover.service"], check=True)
    subprocess.run(["systemctl", "start", "papermind.service"], check=True)
    wait(lambda: running(after) and documents() == 1, "Beim Neustart zurückgesetzt")

    csrf = login()
    ask("/api/update/check", b"", **{"X-CSRF": csrf})
    wait(lambda: not any((STATE / "request").iterdir()), "Anfrage aus dem Dashboard angekommen")
    wait(lambda: not active("papermind-update.service"), "Suche beendet", 90)
    need(running(after), "Papermind läuft")

    # Last, because the checks above count the documents.
    standard = Path(DB).parent / "scannereingang"
    wait(standard.is_dir, "Standardordner für Scans angelegt")
    scans = Path("/srv/scans")
    for folder in (scans, Path("/opt/scans")):
        folder.mkdir()
    need(choose_folder(csrf, str(scans)) == 400, "Ordner ohne Schreibrecht abgelehnt")
    for folder in (scans, Path("/opt/scans")):
        shutil.chown(folder, "papermind-app", "papermind-app")
    need(choose_folder(csrf, "/opt/scans") == 400, "Ordner außerhalb der erlaubten Orte abgelehnt")
    need(choose_folder(csrf, str(scans)) == 200, "Eigener Ordner übernommen")
    (scans / "Scan.pdf").write_bytes(small_pdf())
    shutil.chown(scans / "Scan.pdf", "papermind-app", "papermind-app")

    def collected():
        problems = json.loads(ask("/api/catalog"))["problems"]
        if problems:
            need(False, f"Scannereingang meldet {problems}")
        return documents() == 2 and not any(scans.iterdir())

    wait(collected, "Scan abgeholt und entfernt", 300)


if __name__ == "__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
