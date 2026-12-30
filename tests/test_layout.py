import json

from test_local_ai import ai, switch  # noqa: F401
from test_portal import ADMIN_PASSWORD, PASSWORD, login

from archiv import copies, layout, local_ai
from archiv.core import label
from archiv.web import make_app, set_password


def owner(store):
    set_password(store, ADMIN_PASSWORD)
    app = make_app(store, False)
    return login(app, "archiv", ADMIN_PASSWORD)


def test_tiles_are_kept(store):
    web = owner(store)
    start = web.get("/api/layout").json()
    assert [t["key"] for t in start["tiles"]] == list(layout.TILES)
    assert {t["key"]: t["size"] for t in start["tiles"]}["sent"] == "small"
    tiles = [
        {"key": "received", "size": "medium"},
        {"key": "gibt-es-nicht", "size": "small"},
        {"key": "received", "size": "small"},
        # This tile has no such size.
        {"key": "documents", "size": "wide"},
    ]
    assert web.put("/api/layout/done", json={"done": ["check"]}).is_success
    web.put("/api/layout", json={"tiles": tiles})
    saved = web.get("/api/layout").json()
    assert saved["tiles"] == [
        {"key": "received", "size": "medium"},
        {"key": "documents", "size": "small"},
    ]
    assert saved["done"] == ["check"]
    # The page brings the arrangement along, so nothing jumps.
    assert "&#34;received&#34;" in web.get("/").text
    assert web.put("/api/layout", json={"tiles": []}).json()["tiles"] == []
    assert web.put("/api/layout", json={"tiles": [{"key": "a", "size": "x"}]}).status_code == 422
    for key, (_, sizes, size) in layout.TILES.items():
        assert size in sizes and set(sizes) <= set(layout.SIZES), key


def fill(store, web):
    web.put("/api/layout", json={"tiles": [{"key": "log", "size": "wide"}]})
    web.put("/portal/name", json={"name": "Mein Archiv"})
    web.put("/portal/blank-pages", json={"scanner": False, "upload": True})
    web.put("/api/filters/new", json={"name": "Letzter Monat", "period": "lastmonth"})
    web.put("/api/favorite?tag=Steuer&on=true")
    web.put("/api/alias?alias=SW%20Nord&party=Stadtwerke%20Nord")
    rule = {"phrase": "Stromlieferung", "field": "tags", "value": "Wohnen", "auto": True}
    assert web.post("/api/rules?apply=true", json=rule).is_success


def test_settings_come_back(store, ai):  # noqa: F811
    web = owner(store)
    fill(store, web)
    switch(store, ai, key="geheim")
    with store.connect() as db:
        before = copies.collect(db)
    assert len(web.post("/portal/copies", json={"name": " Mein Stand "}).json()["items"]) == 1
    item = web.get("/portal/copies").json()["items"][0]
    assert (item["name"], item["automatic"]) == ("Mein Stand", 0)
    file = web.get(f"/portal/copies/{item['id']}/file")
    assert "papermind-mein-stand.json" in file.headers["content-disposition"]
    assert "geheim" not in file.text and file.json()["ai"]["address"] == ai.url

    web.put("/api/layout", json={"tiles": []})
    web.put("/portal/name", json={"name": ""})
    web.delete("/api/filters/lastweek")
    web.put("/api/favorite?tag=Steuer&on=false")
    web.put("/api/favorite?tag=Neu&on=true")
    web.delete("/api/alias?alias=SW%20Nord")
    web.delete("/api/rules/1")
    other = {"phrase": "Wasser", "field": "tags", "value": "Garten", "auto": False}
    web.post("/api/rules?apply=true", json=other)
    answer = web.post(f"/portal/copies/{item['id']}/restore")
    assert answer.json() == {"notes": []}, answer.text
    with store.connect() as db:
        assert copies.collect(db) == before
        assert local_ai.Service.load(db).key == "geheim"
    # The state before can be restored as well, also from a file.
    undo = next(i for i in web.get("/portal/copies").json()["items"] if i["automatic"])
    body = web.get(f"/portal/copies/{undo['id']}/file").content
    assert web.post("/portal/copies/file", content=body).is_success
    assert web.get("/api/layout").json()["tiles"] == []
    assert web.delete(f"/portal/copies/{item['id']}").is_success
    assert web.post(f"/portal/copies/{item['id']}/restore").status_code == 400


def test_foreign_copy_cannot_send_documents_away(store, ai):  # noqa: F811
    web = owner(store)
    switch(store, ai, key="geheim")
    with store.connect(True) as db:
        foreign = copies.collect(db).model_dump()
        label(db, "party", "Eigener Absender")
    foreign["ai"] |= {"active": True, "online": True, "address": "https://ki.example.invalid"}
    foreign["aliases"] = {"eigener absender": "Fremd"}
    notes = web.post("/portal/copies/file", content=json.dumps(foreign)).json()["notes"]
    assert len(notes) == 2 and "ausgeschaltet" in notes[0]
    with store.connect() as db:
        service = local_ai.Service.load(db)
    assert not service.active and not service.agreed and service.key == ""
    for wrong in ("kein json", json.dumps(foreign | {"password": "x"}), "{}"):
        answer = web.post("/portal/copies/file", content=wrong)
        assert answer.status_code == 400 and "keine gesicherte" in answer.json()["detail"]


def test_limits_and_rights(store):
    web = owner(store)
    for n in range(copies.MOST):
        assert web.post("/portal/copies", json={"name": f"Stand {n}"}).is_success
    assert web.post("/portal/copies", json={"name": "Einer zu viel"}).status_code == 400
    account = {"login": "viewer", "password": PASSWORD, "role": "reader"}
    web.put("/portal/account", json=account | {"create": True, "active": True})
    reader = login(web.app, "viewer", PASSWORD)
    for url in ("/portal/copies", "/portal/copies/1/file", "/api/layout", "/api/checks"):
        assert reader.get(url).status_code in (403, 404), url
    assert reader.post("/portal/copies/file", content="{}").status_code in (403, 404)
