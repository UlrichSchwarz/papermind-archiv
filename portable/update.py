#!/usr/bin/python3 -IB
"""Update for an installation made by install.sh. Runs as root, with the system Python only.

The web application can only leave an empty request file. This program alone decides what gets
installed: the version on main of the public repository, once it is tagged and its tests on
GitHub have passed. Everything inside the data folder is done with the rights of the application.
"""

import base64
import contextlib
import fcntl
import hashlib
import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.request
from pathlib import Path

REPO = "UlrichSchwarz/papermind-archiv"
REPO_ID = 1507577561
API = "https://api.github.com/repos/" + REPO
ACTIONS = 15368  # App id of GitHub Actions
CHECKS = {"tests", "container", "aktualisierung"}
WANTED = ("archiv", "portable", "install.sh", "papermind.py", "pyproject.toml", "uv.lock")

APP = Path("/opt/papermind-lxc")
OLD = Path("/opt/papermind-lxc.vorher")
BASE = Path("/var/lib/papermind-lxc")
DB = BASE / "data/archiv.sqlite"
UNITS = Path("/etc/systemd/system")
TOOL = Path("/usr/local/sbin/papermind-update")
STATE = Path("/var/lib/papermind-update")
KEEP = STATE / "vorher"
MARK = KEEP / "transaction"
LOCK = Path("/run/papermind-update.lock")
LOG = STATE / "protokoll"
USER = "papermind-app"
RUNNING = ("preflight", "waiting-idle", "backup", "installing")
SERVICE = "papermind.service"
MAIL = "papermind-mail.timer"
OWN = ("papermind-update.path", "papermind-update.timer", "papermind-update-recover.service")

# Runs as the application user, so that a manipulated data folder cannot lead root elsewhere.
DATABASE = """
import hashlib, os, shutil, sqlite3, sys
action, path = sys.argv[1:]
if action == "read":
    db = sqlite3.connect(path, timeout=30, isolation_level=None)
    if db.execute("pragma wal_checkpoint(truncate)").fetchone()[0]:
        sys.exit(1)
    db.execute("begin immediate")
    if db.execute("pragma integrity_check").fetchall() != [("ok",)]:
        sys.exit(1)
    with open(path, "rb") as f:
        shutil.copyfileobj(f, sys.stdout.buffer)
elif action == "write":
    new = path + ".wiederherstellung"
    if os.path.lexists(new):
        os.unlink(new)
    with open(new, "xb") as f:
        shutil.copyfileobj(sys.stdin.buffer, f)
        f.flush()
        os.fsync(f.fileno())
    for end in ("-wal", "-shm", "-journal"):
        if os.path.lexists(path + end):
            os.unlink(path + end)
    os.replace(new, path)
    fd = os.open(os.path.dirname(path), os.O_RDONLY)
    os.fsync(fd)
    with open(path, "rb") as f:
        print(hashlib.file_digest(f, "sha256").hexdigest())
else:
    db = sqlite3.connect("file:" + path + "?mode=ro", uri=True, timeout=30)
    if action == "working":
        print(db.execute("select count(*) from jobs where state='working'").fetchone()[0])
    else:
        print(db.execute("select count(*) from documents").fetchone()[0])
"""


class Stop(Exception):
    """Ends the run with a message for the user. Nothing was changed."""


class Pending(Exception):
    """There is a newer version, but it cannot be installed yet. The message says why."""


class RolledBack(Exception):
    """The new version did not start. The former one runs again."""


def check(ok, reason):
    if not ok:
        raise Stop(reason)


def say(text):
    # The terminal may be gone after a lost SSH connection. The update must still finish.
    with contextlib.suppress(OSError, ValueError):
        print(text, flush=True)


def call(*args, timeout=120):
    return subprocess.run(
        args, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, check=True
    ).stdout


def active(unit):
    state = subprocess.run(
        ["systemctl", "show", unit, "-p", "ActiveState", "--value"], capture_output=True, check=True
    ).stdout
    return state.strip() not in (b"inactive", b"failed")


def number(v):
    if not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", v):
        raise ValueError(v)
    return tuple(map(int, v.split(".")))


def version(folder):
    v = (folder / "archiv/templates/version.html").read_text().strip()
    number(v)
    if tomllib.loads((folder / "pyproject.toml").read_text())["project"]["version"] != v:
        raise ValueError(v)
    return v


def replace(path, data, mode=0o644):
    path.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".papermind.", delete=False) as f:
        f.write(data)
        f.flush()
        os.fchmod(f.fileno(), mode)
        os.fsync(f.fileno())
    os.replace(f.name, path)
    sync(path.parent)


def sync(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load():
    try:
        return json.loads((STATE / "status.json").read_text())
    except (OSError, ValueError):
        return {"history": []}


def note(**fields):
    """What the dashboard shows. It holds versions, times and fixed messages, never file names."""
    if STATE.is_dir():
        replace(STATE / "status.json", json.dumps(load() | fields, ensure_ascii=False).encode())


def progress(v, state):
    """One line per version in the history, the newest first."""
    texts = {
        "preflight": "Neue Version wird vorbereitet. Das dauert einige Minuten.",
        "waiting-idle": "Die neue Version ist vorbereitet. Papermind beginnt keine neuen Dokumente "
        "und wartet höchstens 15 Minuten, bis das laufende fertig ist.",
        "backup": "Papermind wird angehalten und gesichert.",
        "installing": f"Version {v} wird eingesetzt und geprüft.",
    }
    if state in texts:
        say(texts[state])
    history = [h for h in load().get("history", []) if h["version"] != v]
    note(history=[{"version": v, "state": state, "at": int(time.time())}, *history][:6])


# Source of a new version


def fetch(url, limit):
    request = urllib.request.Request(
        url, headers={"User-Agent": "papermind-update", "Accept": "application/vnd.github+json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            check(response.url.startswith("https://"), "Unerwartete Antwort von GitHub.")
            data = response.read(limit + 1)
    except (OSError, http.client.HTTPException):
        raise Stop("GitHub ist nicht erreichbar oder antwortet nicht wie erwartet.") from None
    check(len(data) <= limit, "Unerwartet große Antwort von GitHub.")
    return data


def api(path):
    return json.loads(fetch(API + path, 8 * 1024**2))


def newest(current):
    """Version and commit of a finished release newer than the installed one.

    None means that the installed version is the newest.
    """
    try:
        repo = api("")
        # The number stays the same. Somebody else could take over a name that has become free.
        check(repo["id"] == REPO_ID and repo["default_branch"] == "main", "Falsches Repository.")
        page = api("/contents/archiv/templates/version.html?ref=main")
        v = base64.b64decode(page["content"]).decode().strip()
        if number(v) <= number(current):
            tag = api("/releases/latest")["tag_name"].removeprefix("v")
            if number(tag) > number(current):
                raise Pending(
                    f"Version {tag} ist auf GitHub eingetragen, enthält aber noch Version {v}."
                )
            return None
        if f"refs/tags/v{v}" not in [r["ref"] for r in api(f"/git/matching-refs/tags/v{v}")]:
            raise Pending(f"Version {v} ist fertig, aber noch nicht veröffentlicht.")
        sha = api(f"/commits/tags/v{v}")["sha"]
        check(re.fullmatch("[0-9a-f]{40}", sha), "Unerwarteter Stand auf GitHub.")
        if api(f"/compare/{sha}...main?per_page=1")["status"] not in ("ahead", "identical"):
            raise Pending(f"Die Veröffentlichung von Version {v} gehört nicht zum Hauptzweig.")
        page = api(f"/contents/archiv/templates/version.html?ref={sha}")
        if base64.b64decode(page["content"]).decode().strip() != v:
            raise Pending(f"Die Veröffentlichung von Version {v} enthält eine andere Version.")
        runs = api(f"/commits/{sha}/check-runs?per_page=100")["check_runs"]
        runs = [r for r in runs if r["app"]["id"] == ACTIONS and r["name"] in CHECKS]
        if any(r["conclusion"] not in (None, "success") for r in runs):
            raise Pending(f"Die Tests von Version {v} sind auf GitHub fehlgeschlagen.")
        if {r["name"] for r in runs} != CHECKS or any(r["conclusion"] is None for r in runs):
            raise Pending(f"Die Tests von Version {v} laufen auf GitHub noch.")
    except (ValueError, KeyError, TypeError):
        raise Stop("Unerwartete Antwort von GitHub.") from None
    return v, sha


def download(sha, target):
    archive = target / "paket.tar.gz"
    archive.write_bytes(fetch(f"{API}/tarball/{sha}", 128 * 1024**2))
    source = target / "quelle"
    source.mkdir()
    size = 0
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for entry in tar:
                parts = Path(entry.name).parts[1:]
                if not parts or parts[0] not in WANTED or entry.isdir():
                    continue
                size += entry.size
                check(entry.isfile() and size < 64 * 1024**2, "Unerwarteter Inhalt im Paket.")
                entry.name = str(Path(*parts))
                tar.extract(entry, source, filter="data")
    except (tarfile.TarError, EOFError, OSError):
        raise Stop("Das Paket von GitHub ist unvollständig.") from None
    return source


# Changing the installation


def database(action, source=subprocess.DEVNULL, target=subprocess.PIPE):
    return subprocess.run(
        ["runuser", "-u", USER, "--", "/usr/bin/python3", "-IBc", DATABASE, action, str(DB)],
        stdin=source, stdout=target, stderr=subprocess.DEVNULL, cwd="/", timeout=1800, check=True,
    ).stdout  # fmt: skip


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def healthy(v, seconds=180):
    """The right version answers, protects its data and stays up."""

    def get(path):
        c = http.client.HTTPConnection("127.0.0.1", 8741, timeout=5)
        try:
            c.request("GET", path)
            r = c.getresponse()
            return r.status, r.read(200000)
        finally:
            c.close()

    def answers():
        with contextlib.suppress(OSError, http.client.HTTPException):
            if not DB.exists():
                # The assistant for the first setup shows no version.
                status, page = get("/")
                return status == 200 and b"Papermind" in page
            status, page = get("/login")
            return (
                status == 200
                and f"v{v}<".encode() in page
                and get("/api/status")[0] == 401
                and get("/static/archive.js")[0] == 200
            )
        return False

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if answers():
            time.sleep(4)
            return active(SERVICE) and answers()
        # A version that keeps crashing will not recover. Keep the interruption short.
        if int(call("systemctl", "show", SERVICE, "-p", "NRestarts", "--value")) >= 3:
            return False
        time.sleep(1)
    return False


def place_units(new, old):
    """Install the unit files of the release. Files changed by hand stay as they are."""
    kept = []
    for source in sorted(new.glob("portable/papermind*.*")):
        if source.suffix not in (".service", ".timer", ".path"):
            continue
        target, former = UNITS / source.name, old / "portable" / source.name
        data = source.read_bytes()
        if target.exists():
            present = target.read_bytes()
            if present == data:
                continue
            if not former.exists() or former.read_bytes() != present:
                kept.append(source.name)
                continue
        elif former.exists():
            continue  # Removed on purpose.
        replace(target, data)
    call("systemctl", "daemon-reload")
    return kept


def restore():
    """Back to the state before the switch. Can be repeated after an interruption."""
    call("systemctl", "stop", SERVICE)
    if OLD.exists():
        if APP.exists():
            shutil.rmtree(APP)
        OLD.rename(APP)
        sync(APP.parent)
    for path in UNITS.glob("papermind*.*"):
        if path.is_file() and not path.is_symlink() and not (KEEP / "units" / path.name).exists():
            path.unlink()
    for path in (KEEP / "units").iterdir():
        replace(UNITS / path.name, path.read_bytes())
    copy = KEEP / "archiv.sqlite"
    if copy.exists():
        with copy.open("rb") as f:
            written = database("write", f).decode().strip()
        if written != digest(copy):
            raise RuntimeError("Wiederherstellung")
    os.sync()
    MARK.unlink(missing_ok=True)
    sync(KEEP)
    call("systemctl", "daemon-reload")


def recover(boot=False):
    """After a power failure or a killed update. During boot systemd starts the services itself."""
    if not MARK.exists():
        # Killed before the switch. Nothing was changed, but the dashboard must not wait forever.
        for last in load().get("history", [])[:1]:
            if last["state"] in RUNNING:
                progress(last["version"], "stopped")
        return
    v, mail = MARK.read_text().split()
    say("Eine unterbrochene Aktualisierung wird zurückgesetzt.")
    restore()
    progress(v, "rolled-back")
    if not boot:
        call("systemctl", "reset-failed", SERVICE)
        call("systemctl", "start", SERVICE, *([MAIL] if mail == "an" else []))


def quiet(v):
    """Wait until no document is being read and no mail is being fetched."""
    end = time.monotonic() + 900
    # The application reads this state and begins no further document. The pause lets it notice.
    progress(v, "waiting-idle")
    time.sleep(2)
    while time.monotonic() < end:
        busy = active("papermind-mail.service")
        if not busy and active(SERVICE) and DB.exists():
            try:
                busy = database("working").strip() != b"0"
            except subprocess.CalledProcessError:
                busy = True
        if not busy:
            return
        time.sleep(3)
    raise Stop(
        "Das laufende Dokument oder der Mailabruf wurde nicht rechtzeitig fertig. "
        "Bitte später erneut versuchen. "
        "Es wurde nichts geändert."
    )


def back_up():
    """Program, database and unit files. Originals never change, so they stay where they are."""
    if KEEP.exists():
        shutil.rmtree(KEEP)
    (KEEP / "units").mkdir(parents=True, mode=0o700)
    KEEP.chmod(0o700)
    for path in UNITS.glob("papermind*.*"):
        if path.is_file() and not path.is_symlink():
            shutil.copy2(path, KEEP / "units" / path.name)
    if DB.exists():
        try:
            with (KEEP / "archiv.sqlite").open("xb") as f:
                database("read", target=f)
        except subprocess.CalledProcessError:
            raise Stop(
                "Die Datenbank ließ sich nicht fehlerfrei sichern. Es wurde nichts geändert."
            ) from None
    if OLD.exists():
        shutil.rmtree(OLD)
    os.sync()


def switch(new, v):
    current = version(APP)
    mail = active(MAIL)
    try:
        # No new fetch may start. One that is running gets the time to finish.
        if mail:
            call("systemctl", "stop", MAIL)
        quiet(v)
        progress(v, "backup")
        count = database("count") if DB.exists() else None
        call("systemctl", "stop", SERVICE)
        back_up()
        try:
            replace(MARK, f"{v} {'an' if mail else 'aus'}".encode(), 0o600)
            progress(v, "installing")
            APP.rename(OLD)
            new.rename(APP)
            sync(APP.parent)
            kept = place_units(APP, OLD)
            call("systemctl", "reset-failed", SERVICE)
            call("systemctl", "start", SERVICE)
            if not healthy(v) or (count and int(database("count")) < int(count)):
                raise RuntimeError("Prüfung nach dem Start")
            MARK.unlink()
            sync(KEEP)
        except BaseException:  # noqa: BLE001
            # From here on nothing may interrupt the way back.
            for name in (signal.SIGINT, signal.SIGTERM):
                signal.signal(name, signal.SIG_IGN)
            say("Die neue Version läuft nicht. Die vorherige wird zurückgespielt.")
            restore()
            call("systemctl", "reset-failed", SERVICE)
            call("systemctl", "start", SERVICE)
            raise RolledBack(healthy(current)) from None
    finally:
        # With a mark left, only a complete reset may start the archive again.
        if not MARK.exists():
            call("systemctl", "start", SERVICE, *([MAIL] if mail else []))
    return kept


def install(source, v, *offline):
    current = version(APP)
    check(version(source) == v, "Die Versionsnummer im Paket stimmt nicht.")
    prepare_state()
    used = int(call("du", "-sxk", str(APP)).split()[0]) * 1024
    size = DB.stat().st_size if DB.exists() else 0
    for folder, need in ((APP.parent, 2 * used), (STATE, 2 * size)):
        check(
            shutil.disk_usage(folder).free > need + 1024**3,
            "Zu wenig freier Speicherplatz für die Aktualisierung. Es wurde nichts geändert.",
        )
    with tempfile.TemporaryDirectory(prefix=".papermind.", dir=APP.parent) as stage:
        progress(v, "preflight")
        try:
            new = Path(stage) / "app"
            with LOG.open("wb") as log:
                built = subprocess.run(
                    ["bash", str(source / "portable/build.sh"), str(new), *offline],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, timeout=3600, check=False,
                )  # fmt: skip
            check(
                built.returncode == 0 and version(new) == v,
                "Die neue Version ließ sich nicht vorbereiten. Es wurde nichts geändert. "
                f"Der Grund steht in {LOG}.",
            )
            kept = switch(new, v)
        except RolledBack as e:
            progress(v, "rolled-back" if e.args[0] else "install-failed")
            raise Stop(
                "Die neue Version ist nicht sauber gestartet. Die vorherige läuft wieder."
                if e.args[0]
                else "Die Aktualisierung ist fehlgeschlagen. Bitte den Server prüfen."
            ) from None
        except BaseException:
            progress(v, "stopped")
            raise
    progress(v, "installed")
    note(installed=v, error="", kept=kept)
    register(bool(offline))
    say(f"Fertig. Papermind {v} läuft, vorher war es {current}.")
    for name in kept:
        say(f"{name} wurde von Hand angepasst und bleibt so. Vorlage: {APP}/portable/{name}")


# Setup and commands


def prepare_state():
    """The parent folder belongs to root, so the application cannot replace anything in it."""
    first = not STATE.exists()
    STATE.mkdir(mode=0o755, exist_ok=True)
    STATE.chmod(0o755)
    request = STATE / "request"
    request.mkdir(mode=0o700, exist_ok=True)
    shutil.chown(request, USER, USER)
    return first


def register(offline=False):
    """Install this program next to the application and switch on what is new."""
    prepare_state()
    replace(TOOL, (APP / "portable/update.py").read_bytes(), 0o755)
    for name in OWN:
        # Somebody who switched a unit off keeps it that way.
        if (STATE / "eingerichtet").exists() or not (UNITS / name).exists():
            continue
        if offline and name.endswith(".timer"):
            continue
        call("systemctl", "enable", *([] if "recover" in name else ["--now"]), name)
    (STATE / "eingerichtet").touch()


def requested():
    """Only the names of the files count. Removed first, so that a request never repeats."""
    found = set()
    for name in ("install", "check"):
        path = STATE / "request" / name
        if os.path.lexists(path):
            found.add(name)
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
    return found


def search():
    current = version(APP)
    found, pending = None, ""
    try:
        found = newest(current)
    except Pending as e:
        pending = str(e)
    note(
        installed=current,
        checked=int(time.time()),
        latest=found[0] if found else current,
        pending=pending,
    )
    return current, found, pending


def run(command, *rest):
    offline = rest[-1:] == ("--offline",)
    if command == "einrichten":
        check(not STATE.exists(), "Die Aktualisierung ist schon eingerichtet.")
        for name in ("service", "path", "timer"):
            shutil.copy(APP / f"portable/papermind-update.{name}", UNITS)
        shutil.copy(APP / "portable/papermind-update-recover.service", UNITS)
        for path in UNITS.glob("papermind-update*"):
            path.chmod(0o644)
        call("systemctl", "daemon-reload")
        register(offline)
        note(installed=version(APP), history=[])
        return
    recover("--beim-start" in rest)
    if command == "zuruecksetzen":
        return
    wish = set()
    if command == "anfrage":
        # The dashboard keeps asking until the answer is there. A busy server takes longer.
        note(searching=int(time.time()))
        wish = requested()
    if command == "ordner":
        source = Path(rest[0]).resolve()
        v, current = version(source), version(APP)
        check(
            number(v) > number(current),
            f"Installiert ist Version {current}, im Ordner liegt {v}. Es gibt nichts zu tun.",
        )
        install(source, v, *(["--offline"] if offline else []))
        return
    current, found, pending = search()
    note(error="")
    if not found:
        say(
            f"Installiert ist {current}. {pending} Bitte später erneut versuchen."
            if pending
            else f"Papermind {current} ist aktuell."
        )
        return
    v, sha = found
    say(f"Installiert ist {current}, verfügbar ist {v}.")
    if command == "pruefen" or (command == "anfrage" and "install" not in wish):
        return
    with tempfile.TemporaryDirectory(prefix="papermind-update.", dir="/var/tmp") as folder:
        install(download(sha, Path(folder)), v)


def main(args):
    commands = {
        (): "installieren",
        ("pruefen",): "pruefen",
        ("anfrage",): "anfrage",
        ("zuruecksetzen",): "zuruecksetzen",
        ("zuruecksetzen", "--beim-start"): "zuruecksetzen",
        ("einrichten",): "einrichten",
        ("einrichten", "--offline"): "einrichten",
    }
    command = commands.get(tuple(args)) or (
        "ordner" if args[0] == "ordner" and args[2:] in ([], ["--offline"]) else None
    )
    check(command and args != ["ordner"], "Aufruf: papermind-update [pruefen]")
    check(os.getuid() == 0, "Bitte als root ausführen.")
    check(
        (APP / "portable/setup.py").is_file() and (UNITS / SERVICE).is_file(),
        "Hier ist kein Papermind installiert, das mit install.sh eingerichtet wurde.",
    )
    with LOCK.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if command == "zuruecksetzen":
                return
            if command == "anfrage":
                requested()
                return
            raise Stop("Es läuft schon eine Aktualisierung.") from None
        try:
            run(command, *args[1:])
        except Stop as e:
            note(error=str(e))
            raise
        except Exception:
            note(error="Unerwarteter Fehler bei der Aktualisierung. Bitte den Server prüfen.")
            raise
        finally:
            if command == "anfrage":
                note(searching=0)


def interrupted(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        main(sys.argv[1:])
    except Stop as e:
        sys.exit("Angehalten: " + str(e))
    except KeyboardInterrupt:
        sys.exit("Abgebrochen. Papermind läuft in der bisherigen Version weiter.")
