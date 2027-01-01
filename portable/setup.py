"""Loopback-only first boot. This process never accepts an age identity."""

import asyncio
import os
import secrets
import shutil
import sys
import tempfile
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import uvicorn
from argon2.exceptions import VerificationError
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

import papermind as pm
from archiv import access
from archiv.web import ph

HERE = Path(__file__).resolve().parent
LOOPBACK = "127.0.0.1"
PORT = 8741
SIZE = 4 * 1024**2
RESERVE = 1024**3


def setup(base, done):
    async def expire():
        while True:
            await asyncio.sleep(60)
            if not busy and expires <= time.monotonic():
                upload.unlink(missing_ok=True)

    @asynccontextmanager
    async def lifespan(_app):
        task = asyncio.create_task(expire())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            upload.unlink(missing_ok=True)

    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, lifespan=lifespan)
    target = base / "data"
    marker = base / "setup.hash"
    staging = base / "incoming"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(mode=0o700)
    upload = staging / "stream"
    session = secrets.token_urlsafe(36)
    expires = 0
    size = 0
    next_try = 0
    busy = False
    rules = access.Access()

    def error(code=400, detail=""):
        return JSONResponse({"ok": False, "detail": detail}, code)

    @app.middleware("http")
    async def guard(req: Request, call_next):
        if req.headers.get("host") != f"127.0.0.1:{PORT}":
            return error(403)
        if req.method == "POST":
            if (
                req.headers.get("origin") != f"http://127.0.0.1:{PORT}"
                or req.headers.get("x-setup") != "1"
            ):
                return error(403)
            length = req.headers.get("content-length", "")
            if "transfer-encoding" in req.headers or not length.isdigit() or int(length) > SIZE:
                return error(413)
        response = await call_next(req)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; script-src 'self' 'sha256-nRAOeC1zAMBdU5/zi89126kIXiPkbINC0XfedrVIZKo='",
            }
        )
        return response

    app.mount("/vendor", StaticFiles(directory=HERE / "vendor"), name="vendor")

    @app.get("/")
    def page():
        return FileResponse(HERE / "setup.html")

    @app.get("/setup.js")
    def script():
        return FileResponse(HERE / "setup.js", media_type="text/javascript")

    @app.get("/ask.js")
    def questions():
        return FileResponse(HERE.parent / "archiv/static/ask.js", media_type="text/javascript")

    @app.get("/setup.css")
    def style():
        return FileResponse(HERE / "setup.css", media_type="text/css")

    def activate(empty):
        with tempfile.TemporaryDirectory(dir=staging) as tmp:
            candidate = Path(tmp) / "data"
            if empty:
                with pm.Archive(candidate).connect() as db:
                    db.execute(
                        "INSERT OR REPLACE INTO settings VALUES ('password',?)",
                        (marker.read_text(),),
                    )
                count = 0
            else:
                with upload.open("rb") as src:
                    count = pm.receive(src, candidate)
                with pm.Archive(candidate).connect() as db:
                    pm.require(
                        db.execute("SELECT value FROM settings WHERE key='password'").fetchone()
                    )
            if rules.mode != "tunnel":
                access.save(candidate, rules)
            pm.require(not os.path.lexists(target))
            upload.unlink(missing_ok=True)
            candidate.rename(target)
        return count

    @app.post("/setup/{action}")
    async def api(action: str, req: Request):
        nonlocal expires, size, next_try, busy, session, rules
        if busy or os.path.lexists(target):
            return error(409)
        busy = True
        try:
            now = time.monotonic()
            if action == "login":
                if now < next_try or int(req.headers["content-length"]) > 1024:
                    return error(429)
                next_try = now + 2
                try:
                    await run_in_threadpool(ph.verify, marker.read_text(), await req.body())
                except VerificationError:
                    return error(401)
                upload.unlink(missing_ok=True)
                size = 0
                session = secrets.token_urlsafe(36)
                expires = now + 3600
                return {"session": session, "network": access.overview()}
            if expires <= now or not secrets.compare_digest(
                req.headers.get("x-session", ""), session
            ):
                return error(401)
            expires = now + 3600
            if action == "access":
                wanted = access.Access.model_validate_json(await req.body())
                pm.require(wanted.mode == "tunnel" or access.available())
                try:
                    rules = wanted.checked()
                except ValueError as exc:
                    return error(400, str(exc))
                return rules.model_dump()
            if action in ("cancel", "begin"):
                upload.unlink(missing_ok=True)
                size = 0
                if action == "begin":
                    expected = int((await req.body()).decode())
                    if not 0 < expected or 2 * expected + RESERVE > shutil.disk_usage(base).free:
                        return error(507)
                    pm.write_private(upload, b"")
                    size = expected
                return {"ok": True}
            if action == "chunk":
                offset = int(req.headers.get("x-offset", "-1"))
                chunk = await req.body()
                if not chunk or offset != upload.stat().st_size or offset + len(chunk) > size:
                    return error(409)
                if shutil.disk_usage(base).free < len(chunk) + RESERVE:
                    return error(507)
                with upload.open("ab") as f:
                    f.write(chunk)
                return {"ok": True}
            if action not in ("new", "finish"):
                return error()
            if action == "finish" and not (size > 0 and upload.stat().st_size == size):
                return error(409)
            total = await run_in_threadpool(activate, action == "new")
            marker.unlink(missing_ok=True)
            done()
            return {"total": total, "links": access.links() if rules.mode != "tunnel" else []}
        except Exception:  # noqa: BLE001
            return error()
        finally:
            busy = False

    return app


def main():
    os.umask(0o077)
    base = Path(os.environ["PAPERMIND_ROOT"])
    target = base / "data"
    marker = base / "setup.hash"
    if sys.argv[1:] == ["init"]:
        pm.require(not os.path.lexists(target))
        phrase = pm.ask(True)
        pm.require(12 <= len(phrase) <= 256)
        pm.write_private(marker, ph.hash(phrase).encode())
        return
    if os.path.lexists(target):
        pm.require((target / "archiv.sqlite").is_file())
        os.environ["ARCHIV_HOME"] = str(target)
        os.execl(sys.executable, sys.executable, "-B", "-m", "archiv", "serve")
    pm.require(marker.is_file())

    def done():
        server.should_exit = True

    server = uvicorn.Server(
        uvicorn.Config(
            setup(base, done),
            host=LOOPBACK,
            port=PORT,
            access_log=False,
            proxy_headers=False,
            log_level="critical",
        )
    )
    server.run()


if __name__ == "__main__":
    main()
