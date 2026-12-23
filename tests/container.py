"""Run inside the container with this folder mounted, see tests.yml."""

import shutil
import subprocess
import sys
import tempfile
from io import BytesIO
from pathlib import Path

sys.path.insert(0, "/app")

from PIL import Image, ImageDraw, ImageFont

from archiv.core import Archive
from archiv.processing import process_one
from archiv.search import search
from archiv.transfer import backup, keygen, restore

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    store = Archive(tmp / "archiv")
    picture = Image.new("RGB", (1240, 1754), "white")
    font = ImageFont.load_default(60)
    ImageDraw.Draw(picture).text((100, 200), "Rechnung Haftpflicht", font=font, fill="black")
    picture.save(tmp / "scan.png")
    shutil.copyfile(Path(__file__).with_name("foto.heic"), tmp / "foto.heic")
    (tmp / "brief.html").write_text("<p>Vertrag Haftpflicht</p>")
    subprocess.run(
        ["libreoffice", "--headless", "--convert-to", "docx:Office Open XML Text", "brief.html"],
        cwd=tmp,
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
