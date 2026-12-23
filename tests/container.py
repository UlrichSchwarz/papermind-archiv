"""Run inside the container with this folder mounted, see tests.yml."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from io import BytesIO
from pathlib import Path

sys.path.insert(0, "/app")

from PIL import Image, ImageDraw, ImageFont

from archiv import isolation
from archiv.core import Archive
from archiv.processing import process_one
from archiv.search import search
from archiv.transfer import backup, keygen, restore

status = dict(line.split(":\t", 1) for line in Path("/proc/self/status").read_text().splitlines())
assert os.getuid() and not int(status["CapEff"], 16) and not int(status["CapBnd"], 16)
assert status["NoNewPrivs"] == "1" and status["Seccomp"] == "2"
assert os.statvfs("/").f_flag & os.ST_RDONLY

PROBE = """
import json, os, socket
result = {
    "net": [name for _, name in socket.if_nameindex()],
    "pids": sum(name.isdigit() for name in os.listdir("/proc")),
    "seen": [p for p in ("/data", "/app/archiv", "/tests", SECRET) if os.path.exists(p)],
}
json.dump(result, open("probe.json", "w"))
"""

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    store = Archive(tmp / "archiv")
    # The document sandbox sees neither the network nor the archive nor other processes.
    (tmp / "probe").mkdir()
    (tmp / "work").mkdir()
    (tmp / "probe/extract.py").write_text(f"SECRET = {str(store.db)!r}\n" + PROBE)
    base, isolation.BASE = isolation.BASE, tmp / "probe"
    isolation.sandbox(tmp / "work", tmp / "work/input.pdf")
    isolation.BASE = base
    probe = json.loads((tmp / "work/probe.json").read_text())
    assert probe["net"] == ["lo"] and not probe["seen"] and probe["pids"] <= 2, probe

    picture = Image.new("RGB", (1240, 1754), "white")
    font = ImageFont.load_default(60)
    ImageDraw.Draw(picture).text((100, 200), "Rechnung Haftpflicht", font=font, fill="black")
    picture.save(tmp / "scan.png")
    shutil.copyfile(Path(__file__).with_name("foto.heic"), tmp / "foto.heic")
    (tmp / "brief.html").write_text("<p>Vertrag Haftpflicht</p>")
    subprocess.run(
        ["libreoffice", "--headless", "--convert-to", "docx:Office Open XML Text", "brief.html"],
        cwd=tmp,
        env=os.environ | {"HOME": str(tmp)},
        check=True,
    )
    for name in ("scan.png", "foto.heic", "brief.docx"):
        doc, _ = store.ingest(BytesIO((tmp / name).read_bytes()), name)
        process_one(store)
        detail = store.detail(doc)
        assert detail["job"] == "done", (name, detail["error"])
    with store.connect() as db:
        assert search(db, "Haftpflicht")["total"] == 3
    recipient = keygen(tmp / "archive.agekey")
    backup(store, tmp / "kopie.age", recipient)
    assert restore(tmp / "kopie.age", tmp / "neu", tmp / "archive.agekey") == 3
print("Container geprüft.")
