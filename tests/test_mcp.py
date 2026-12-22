import asyncio
import os
import secrets
import socket
import subprocess
import sys
import time

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from test_archive import add, document

from archiv.core import Archive
from archiv.web import digest, set_password


async def exercise(env):
    params = StdioServerParameters(command=sys.executable, args=["-m", "archiv.mcp"], env=env)
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = (await session.list_tools()).tools
        assert {t.name for t in tools} == {"get_document", "search_documents", "read_pages"}
        assert all(t.outputSchema and t.inputSchema for t in tools)

        async def query(q, **extra):
            r = await session.call_tool("search_documents", {"query": {"q": q, **extra}})
            assert not r.isError, r
            return r.structuredContent["hits"]

        assert (await query("Strom"))[0]["page"] == 2
        assert (await query("SW 2026 0314"))[0]["id"] == 1
        assert not await query("Strom", end="2025-12-31")
        assert not await query("Abschlag")
        assert (await query("Nord", tags=["Wohnen"]))[0]["id"] == 1
        assert not await query("Vertraulich")
        assert not await query("Privatbeleg")
        assert not await query("zweitertext")
        assert (await query("Ohne Volltext"))[0]["snippet"] is None
        assert not await query("Strom", kind="Vertrag")
        got = await session.call_tool("get_document", {"document_id": 1})
        assert got.structuredContent["day"] == "2026-03-14"
        got = await session.call_tool("read_pages", {"document_id": 1, "first": 2, "last": 2})
        assert "84,20" in got.structuredContent["pages"][0]["text"]
        assert got.structuredContent["pages"][0]["link"] == env["ARCHIV_URL"] + "/#doc-1-page-2"
        for doc in (2, 3, 33):
            r = await session.call_tool("read_pages", {"document_id": doc, "first": 1, "last": 1})
            assert r.isError
        assert (await session.call_tool("get_document", {"document_id": 3})).isError


async def direct(url, token):
    endpoint = url + "/mcp/agent"
    async with httpx.AsyncClient(trust_env=False, timeout=8) as client:
        assert (await client.post(endpoint, json={})).status_code == 401
        client.headers["Authorization"] = "Bearer " + token
        assert (await client.get(endpoint)).status_code == 405
        async with (
            streamable_http_client(endpoint, http_client=client) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert {t.name for t in tools} == {
                "check_connection",
                "search_documents",
                "get_document",
                "read_pages",
            }
            check = await session.call_tool("check_connection", {})
            assert not check.isError and check.structuredContent == {"connected": True}
            if token == "unused":
                return
            result = await session.call_tool("search_documents", {"query": {"q": ""}})
            assert {r["id"] for r in result.structuredContent["hits"]} == {1, 2}
            for doc in (1, 2, 3):
                meta = await session.call_tool("get_document", {"document_id": doc})
                assert meta.isError == (doc == 3)
                pages = await session.call_tool(
                    "read_pages", {"document_id": doc, "first": 1, "last": 1}
                )
                assert pages.isError == (doc != 1)


def test_stdio(tmp_path):
    store = Archive(tmp_path / "data")
    set_password(store, secrets.token_urlsafe(24))
    for content, title in [
        (document(), "Stromrechnung"),
        (document("zweitertext", None), "Ohne Volltext"),
        (document("Vertraulich", None), "Privatbeleg"),
    ]:
        d = add(store, content)
        store.save(d["id"], {**d, "title": title}, d["revision"])
    token = secrets.token_urlsafe(30)
    key = tmp_path / "client"
    key.write_text(token)
    with store.connect(True) as db:
        db.execute("INSERT INTO clients VALUES (?,?)", ("test", digest(token)))
        db.execute("INSERT INTO clients VALUES (?,?)", ("new", digest("unused")))
        db.executemany("INSERT INTO grants VALUES ('test',?,?)", [(1, 1), (2, 0)])
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = {**os.environ, "ARCHIV_HOME": str(store.home), "ARCHIV_URL": url}
    app = subprocess.Popen([sys.executable, "-m", "archiv", "serve", "--port", str(port)], env=env)
    try:
        for _ in range(50):
            try:
                if httpx.get(url + "/login", timeout=1, trust_env=False).status_code == 200:
                    break
            except httpx.ConnectError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Serverstart fehlgeschlagen.")
        asyncio.run(exercise({"ARCHIV_URL": url, "ARCHIV_CLIENT_KEY": str(key)}))
        asyncio.run(direct(url, "unused"))
        with store.connect() as db:
            assert [
                tuple(row) for row in db.execute("SELECT action,doc FROM events WHERE actor='new'")
            ] == [("check_connection", None)]
        asyncio.run(direct(url, token))
    finally:
        app.terminate()
        app.wait(timeout=10)
