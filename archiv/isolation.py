import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

from .core import BASE


def page_count(work):
    """The validated count from the sandbox, or 0. Bound even a forged one."""
    try:
        fd = os.open(work / "page-count", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return 0
            raw = os.read(fd, 4)
        finally:
            os.close(fd)
    except OSError:
        return 0
    return int(raw) if raw.isdigit() and 1 <= int(raw) <= 200 else 0


def document_timeout(work):
    """Allow two OCR passes, rotation and previews."""
    pages = page_count(work)
    if not pages:
        return 300
    return 300 + (240 if pages > 1 else 0) + 35 * pages


def result_file(p, limit):
    """Results of the sandbox are untrusted. Opening a named pipe would block forever."""
    if p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1 or p.stat().st_size > limit:
        raise ValueError("Ungültige Prüfdatei")
    return p


def read_file(p, limit):
    return result_file(p, limit).read_bytes()


def wait_for_job(proc, work, fixed, heartbeat):
    start = time.monotonic()
    limit = fixed or 300
    while True:
        remaining = limit - (time.monotonic() - start)
        try:
            proc.wait(timeout=min(remaining, 60) if heartbeat else remaining)
            return
        except subprocess.TimeoutExpired:
            if not fixed:
                limit = document_timeout(work)
            if time.monotonic() - start >= limit:
                raise
            if heartbeat:
                heartbeat()


def sandbox(
    work,
    src,
    check=False,
    scanner=False,
    review=False,
    decisions=None,
    unpack=False,
    compose=False,
    inspect=0,
    dates=False,
    heartbeat=None,
):
    work = work.resolve()
    tess = Path(os.environ.get("TESSDATA_PREFIX", BASE.parent / ".runtime/tessdata"))
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(work),
        "TMPDIR": str(work),
        "LANG": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8",
        "OMP_THREAD_LIMIT": "1",
        "OPENBLAS_NUM_THREADS": "1",
    }
    if tess.is_dir():
        env["TESSDATA_PREFIX"] = str(tess.absolute())
    if os.getenv("ARCHIV_DEBUG") == "1":
        env["ARCHIV_DEBUG"] = "1"
    shutil.copyfile(BASE / "extract.py", work / "extract.py")
    cmd = [sys.executable, "-I", "-B", "extract.py", src.name]
    if unpack:
        cmd.append("unpack")
    elif compose:
        cmd.append("compose")
    elif inspect:
        cmd.append("inspect")
    elif dates:
        cmd.append("dates")
    elif check:
        cmd.append("check")
    elif decisions is not None:
        cmd.extend(["filter", str(decisions)])
    elif review:
        cmd.append("review")
    elif scanner:
        cmd.append("scanner")
    deps = [Path(sys.prefix), Path(sys.base_prefix)]
    if os.path.islink(sys.executable):
        # uv links the interpreter through another link. Inside, only the target would exist.
        home = Path(os.readlink(sys.executable)).parent.parent
        if home.is_absolute() and home.resolve() == Path(sys.base_prefix).resolve():
            deps.append(home)
    if tess.is_dir():
        deps.append(tess.absolute())
    if sys.platform == "darwin":
        import json

        readable = " ".join("(subpath " + json.dumps(str(p.resolve())) + ")" for p in deps + [work])
        profile = f"""(version 1)
        (deny default)
        (allow file-map-executable process* sysctl-read file-read-metadata mach-lookup)
        (allow file-read* (literal "/") (subpath "/usr") (subpath "/Library") (subpath "/System")
          (subpath "/opt/homebrew") (subpath "/dev") (subpath "/private/etc")
          (subpath "/private/var/db") {readable})
        (allow file-write* (subpath {json.dumps(str(work))}) (literal "/dev/null"))
        (deny network*)"""
        cmd = ["/usr/bin/sandbox-exec", "-p", profile, *cmd]
    elif sys.platform == "linux" and shutil.which("bwrap"):
        args = [
            "bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
        ]
        for p in [
            Path(x)
            for x in (
                "/usr",
                "/lib",
                "/lib64",
                "/bin",
                "/etc/fonts",
                "/etc/libreoffice",
                "/etc/alternatives",
                "/etc/papersize",
                "/etc/passwd",
                "/var/cache/fontconfig",
                "/etc/ld.so.cache",
            )
        ] + deps:
            if p.exists() and not any(
                str(p).startswith(str(root) + "/") for root in [Path("/usr")]
            ):
                args += ["--ro-bind", str(p), str(p)]
        cmd = [*args, "--bind", str(work), str(work), "--chdir", str(work), "--", *cmd]
    else:
        raise RuntimeError("Keine OCR-Isolation verfügbar. Unter Linux bubblewrap installieren.")
    proc = subprocess.Popen(
        cmd,
        cwd=work,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=None if env.get("ARCHIV_DEBUG") else subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        fixed = 25 if check else (90 if decisions is not None else (300 if unpack else None))
        # One look at a page may take ten seconds.
        fixed = 30 + 11 * inspect if inspect else 90 if dates else fixed
        wait_for_job(proc, work, fixed, heartbeat)
    except BaseException as exc:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
        if isinstance(exc, subprocess.TimeoutExpired):
            raise RuntimeError("Zeitlimit bei der Dokumentverarbeitung erreicht.") from None  # noqa: TRY004
        raise
    if proc.returncode:
        if env.get("ARCHIV_DEBUG"):
            print(proc.returncode, sys.executable, deps, work)
        reason = work / "error.txt"
        if reason.is_file() and not reason.is_symlink() and reason.stat().st_size <= 1000:
            raise ValueError(reason.read_text())
        raise RuntimeError("Isolierte Verarbeitung fehlgeschlagen. Systemabhängigkeiten prüfen.")
