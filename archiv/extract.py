"""Runs only inside the job sandbox. No access to the application database."""

import errno
import json
import os
import re
import resource
import shutil
import subprocess
import sys
from pathlib import Path

import pymupdf as pdf
from PIL import Image, ImageOps, ImageSequence

# Phone cameras deliver up to 200 megapixels. Pillow refuses twice this value.
Image.MAX_IMAGE_PIXELS = 110_000_000
OCR_PIXELS = 40_000_000
MAX_PAGES = 200


def ocr_timeout(pages):
    """Budget per OCR pass. An individual Tesseract page still has its own limit."""
    if not 1 <= pages <= MAX_PAGES:
        raise ValueError("Ungültige Seitenzahl.")
    return 240 + 20 * (pages - 1)


# Also shown as a page warning. The owner still sees the page and decides without its text.
LATE = "Zeitlimit der Texterkennung erreicht"


def run_ocr(command, pages):
    """Return the result and the pages without text because time ran out."""
    try:
        result = subprocess.run(
            command, capture_output=True, timeout=ocr_timeout(len(pages)), check=False
        )
    except subprocess.TimeoutExpired:
        return None, set(pages)
    # OCRmyPDF skips a page that takes too long and may still return success.
    late = re.findall(rb"^\s*(\d+) \[tesseract\] took too long to OCR", result.stderr, re.MULTILINE)
    return result, {int(n) for n in late}


def without_edge_shadows(image):
    """Mask only long, smooth grey bands that reach a scanner edge."""

    def mask(view, band):
        if (
            sum(b - a >= 6 for a, b, _ in band) >= view.height * 0.4
            and min(x for x, _, _ in band) <= 2
        ):
            for start, end, row in band:
                view.paste(255, (start, row, end, row + 1))

    view = image
    depth = min(image.size) // 16
    for _ in range(4):
        view = view.transpose(Image.Transpose.ROTATE_90)
        h = view.height
        strip = view.crop((0, 0, depth, h)).tobytes()
        band = []
        for y in range(h):
            line = strip[y * depth : (y + 1) * depth]
            match = re.search(rb"^[\x96-\xef]+|[\x96-\xef]{6,}", line)
            if match:
                a, b = match.span()
                # Leave protruding marks visible when they touch the shadow.
                if band and abs(a - band[-1][0]) <= 1:
                    b = min(b, band[-1][1] + 1)
            if (
                not match
                or b == depth
                or b - a > 40
                or (band and (abs(a - band[-1][0]) > 2 or abs(b - band[-1][1]) > 2))
            ):
                mask(view, band)
                band.clear()
            if match and b < depth and b - a <= 40:
                band.append((a, b, y))
        mask(view, band)
    return view


def looks_empty(image):
    """Reject even sparse dark marks. Allow only pale edge shadows and isolated specks."""
    if min(image.size) < 500:
        return False
    if image.getextrema()[0] < 150:
        return False
    core = without_edge_shadows(image)
    area = core.width * core.height
    hist = core.histogram()
    if sum(hist[:200]) > area * 0.00009 or sum(hist[:240]) > area * 0.00065:
        return False
    for step, threshold in [(4, 204), (8, 226)]:
        reduced = core.resize((core.width // step, core.height // step), Image.Resampling.BOX)
        if reduced.getextrema()[0] < threshold:
            return False
    return True


def blank_scan(page):
    if (
        page.get_text().strip()
        or page.first_annot
        or page.first_widget
        or page.get_links()
        or page.get_drawings()
    ):
        return False
    scale = min(3, 1600 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pdf.Matrix(scale, scale), colorspace=pdf.csGRAY, alpha=False)
    return looks_empty(Image.frombytes("L", (pix.width, pix.height), pix.samples))


def orientation(page):
    """Return the clockwise correction for the displayed page and whether to apply it."""
    scale = min(2.5, 2200 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pdf.Matrix(scale, scale), colorspace=pdf.csGRAY, alpha=False)
    return direction(pix.tobytes("png"), round(72 * scale))


def direction(image, dpi):
    try:
        result = subprocess.run(
            [
                "tesseract",
                "stdin",
                "stdout",
                "-l",
                "osd",
                "--psm",
                "0",
                "--dpi",
                str(dpi),
            ],
            input=image,
            capture_output=True,
            timeout=10,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 0, False
    if result.returncode:
        return 0, False
    angle = re.search(rb"Rotate: (90|180|270)\b", result.stdout)
    score = re.search(rb"Orientation confidence: ([0-9.]+)", result.stdout)
    # Below 8 the page stays as it is. From 2 on the user gets a hint instead.
    if angle and score and float(score[1]) >= 2:
        return int(angle[1]), float(score[1]) >= 8
    return 0, False


def candidate(page, number):
    """Generate an uncropped image inside the network-isolated OCR process."""
    if (
        page.get_text().strip()
        or page.first_annot
        or page.first_widget
        or page.get_links()
        or page.get_drawings()
    ):
        return False
    scale = min(3, 1600 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pdf.Matrix(scale, scale), colorspace=pdf.csGRAY, alpha=False)
    image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    w, h = image.size
    if min(w, h) < 500:
        return False
    inner = image.crop((int(w * 0.06), int(h * 0.06), int(w * 0.94), int(h * 0.94)))
    hist = inner.histogram()
    if sum(hist[:150]) > 10 or sum(hist[:200]) > 100 or sum(hist[:240]) > 1000:
        return False
    # Guard against marginal signatures and stamps as well as tiny pencil notes.
    if not looks_empty(image):
        clean = without_edge_shadows(image)
        # Allow isolated scanner specks, but no dense patches in the writing area.
        if sum(clean.histogram()[:150]) > 10 or not looks_empty(inner):
            return False
        for step, limit in [(4, 204), (8, 226)]:
            if clean.resize((w // step, h // step), Image.Resampling.BOX).getextrema()[0] < limit:
                return False
    image.thumbnail((1200, 1200))
    image.save(f"candidate-{number}.jpg", quality=93)
    return True


def removed_note(numbers):
    return " · Leerseite entfernt: " + ", ".join(map(str, numbers))


def apply_decisions(original):
    """Filter a separate copy. Refuse any discrepancy in retained pages."""
    removed = json.loads(sys.argv[3])
    rows = json.loads(Path("pages.json").read_text())
    with pdf.open("ocr.pdf") as old, pdf.open("ocr.pdf") as copy:
        if (
            len(rows) != len(old)
            or len(old) != len(original)
            or not removed
            or len(removed) >= len(rows)
            or original.is_repaired
            or old.is_repaired
        ):
            raise ValueError("Keine sichere Seitenauswahl.")
        for n in sorted(removed, reverse=True):
            if (
                not 1 <= n <= len(rows)
                or rows[n - 1]["text"]
                or old[n - 1].get_text().strip()
                or not candidate(original[n - 1], n)
            ):
                raise ValueError("Leerseite nicht bestätigt.")
            copy.delete_page(n - 1)
        copy.save("filtered.pdf", garbage=3)
        result = []
        with pdf.open("filtered.pdf") as new:
            if len(new) != len(rows) - len(removed) or new.is_repaired:
                raise ValueError("Seitenzahl abweichend.")
            for n, row in enumerate(rows, 1):
                if n in removed:
                    continue
                k = len(result) + 1
                a, b = old[n - 1], new[k - 1]
                if (
                    a.rect != b.rect
                    or a.rotation != b.rotation
                    or a.get_text() != b.get_text()
                    or a.get_pixmap().digest != b.get_pixmap().digest
                    or len(a.get_links()) != len(b.get_links())
                ):
                    raise ValueError("Seitenprüfung fehlgeschlagen.")
                row["number"] = k
                row["source"] += f" · Originalseite {n} von {len(rows)}" + removed_note(removed)
                result.append(row)
    os.replace("filtered.pdf", "ocr.pdf")
    Path("pages.json").write_text(json.dumps(result))
    Path("removed.json").write_text(json.dumps(removed))


def header(message, name):
    """The parser fails on some malformed headers. Show those as they were sent."""
    try:
        value = str(message.get(name, ""))
    except Exception:  # noqa: BLE001
        raw = (str(v) for k, v in message.raw_items() if k.lower() == name.lower())
        value = " ".join(next(raw, "").split())
    return value.encode("utf-8", "replace").decode()


def mail_parts(src, unpack=False):
    from email import policy
    from email.parser import BytesParser
    from email.utils import parseaddr, parsedate_to_datetime
    from html.parser import HTMLParser
    from zoneinfo import ZoneInfo

    class Plain(HTMLParser):
        def __init__(self):
            super().__init__()
            self.skip = 0
            self.out = []

        def handle_starttag(self, tag, attrs):
            # The end tag of head is optional, so only its visible part is named here.
            if tag in ("script", "style", "title"):
                self.skip += 1
            if tag in ("br", "p", "div", "tr", "li"):
                self.out.append("\n")

        def handle_endtag(self, tag):
            if tag in ("script", "style", "title") and self.skip:
                self.skip -= 1
            if tag in ("td", "th"):
                self.out.append(" ")

        def handle_data(self, data):
            if not self.skip:
                self.out.append(data)

    if src.stat().st_size > 40 * 1024**2:
        raise ValueError("E-Mail über 40 MiB.")
    msg = BytesParser(policy=policy.default).parsebytes(src.read_bytes())
    if not any(header(msg, k) for k in ("Subject", "From", "Date", "Message-ID")):
        raise ValueError("Kein gültiger Nachrichtenkopf.")
    if msg.defects:
        raise ValueError("Unvollständige E-Mail.")
    sender = header(msg, "From")
    subject = header(msg, "Subject")
    stamp = header(msg, "Date")
    name, address = parseaddr(sender)
    try:
        sent = parsedate_to_datetime(stamp)
        # Same day as in local_day() of transfer.py. The sandbox cannot import the package.
        if sent.tzinfo:
            sent = sent.astimezone(ZoneInfo("Europe/Berlin"))
        day = sent.date().isoformat()
    except (ValueError, TypeError, OverflowError):
        day = ""
    meta = {
        "title": subject.strip()[:240] or "E-Mail",
        "party": (name or address)[:240],
        "day": day,
        "kind": "E-Mail",
    }
    lines = [
        "Von: " + sender,
        "An: " + header(msg, "To"),
        "Datum: " + stamp,
        "Betreff: " + subject,
        "",
    ]
    files = []
    damaged = []
    forwarded = []
    # Found since a later version. At the end they leave the numbers of known attachments alone.
    late = []

    def add_text(part):
        if part.get_content_charset("us-ascii") == "us-ascii":
            # Often missing or wrong. Real ASCII is also valid UTF-8.
            data = part.get_payload(decode=True) or b""
            try:
                content = data.decode()
            except UnicodeDecodeError:
                content = data.decode("cp1252", "replace")
        else:
            try:
                content = part.get_content()
            except LookupError:
                content = part.get_payload(decode=True).decode("utf-8", "replace")
        if part.get_content_type() == "text/html":
            parser = Plain()
            parser.feed(content)
            content = "".join(parser.out)
        lines.append(content)

    def read_body(message):
        body = message.get_body(preferencelist=("plain", "html"))
        if body:
            add_text(body)
        return body

    def store(filename, data):
        if len(files) >= 100:
            raise ValueError("Zu viele Anhänge.")
        lines.append("Anhang: " + filename)
        files.append(filename)
        if not data:
            damaged.append(len(files))
        elif unpack:
            Path(f"part-{len(files)}").write_bytes(data)

    def visit(part, body, alternative=False):
        """Inside an alternative the body already carries the text of the other versions."""
        if part is body:
            return
        if part.get_content_type() == "message/rfc822" and part.is_multipart():
            forwarded.append(part)
            return
        if part.get_content_maintype() == "multipart":
            if not part.is_multipart():
                late.append(("Unlesbarer Nachrichtenteil.eml", None))
                return
            if part.get_content_subtype() == "alternative" and not alternative:
                alternative = True
                if not any(p is body for p in part.walk()):
                    body = read_body(part)
            for child in part.iter_parts():
                visit(child, body, alternative)
            return
        filename = part.get_filename()
        kind = part.get_content_type()
        if not filename and not part.is_attachment():
            if kind in ("text/plain", "text/html") and not alternative:
                add_text(part)
            if kind != "application/pdf":
                return
        data = part.get_payload(decode=True)
        if part.defects:
            data = None
        if filename or part.is_attachment():
            default = "Anhang.pdf" if kind == "application/pdf" else "Anhang.bin"
            store(Path((filename or default).replace(chr(92), "/")).name, data)
        else:
            late.append(("Anhang.pdf", data))

    def forwarded_file(part):
        inner = part.get_payload(0)
        title = header(inner, "Subject").strip()[:200] or "Weitergeleitete Nachricht"
        filename = Path((part.get_filename() or title.replace("/", "-")).replace(chr(92), "/")).name
        if not filename.lower().endswith(".eml"):
            filename += ".eml"
        if unpack and (part.defects or inner.defects or not inner.keys()):
            store(filename, None)
            return None
        # Without refolding the bytes and their checksum stay the same on every retrieval.
        store(filename, inner.as_bytes(policy=policy.default.clone(refold_source="none")))
        return inner

    visit(msg, read_body(msg))
    # Forwarded messages come last, so attachment numbers of known mails stay valid.
    # shortcut: one level deep, a message nested further is kept as a file only.
    direct, forwarded = forwarded, []
    for part in direct:
        inner = forwarded_file(part)
        if inner is None:
            continue
        lines += ["", "Weitergeleitete Nachricht", "Von: " + header(inner, "From")]
        lines += ["Betreff: " + header(inner, "Subject"), ""]
        visit(inner, read_body(inner))
    for part in forwarded:
        forwarded_file(part)
    for filename, data in late:
        store(filename, data)
    Path("mail.json").write_text(json.dumps({"meta": meta, "files": files, "damaged": damaged}))
    return "\n".join(lines).replace(chr(0), "")


def render_text(text):
    import textwrap
    from html import escape

    if len(text) > 1_000_000:
        raise ValueError("Text zu lang für die Vorschau.")
    lines = []
    for line in text.splitlines():
        lines.extend(textwrap.wrap(line, width=78, replace_whitespace=True) or [""])
        if len(lines) > 12000:
            raise ValueError("Zu viele Textzeilen.")
    safe = "<br>".join(escape(line) for line in lines)
    story = pdf.Story(
        html="<div>" + safe + "</div>", user_css="div {font-family: sans-serif; font-size: 11pt;}"
    )
    writer = pdf.DocumentWriter("scan.pdf")
    for _ in range(MAX_PAGES):
        device = writer.begin_page(pdf.Rect(0, 0, 595, 842))
        more, _ = story.place(pdf.Rect(32, 32, 563, 810))
        story.draw(device)
        writer.end_page()
        if not more:
            writer.close()
            return Path("scan.pdf")
    raise ValueError("Text überschreitet 200 Seiten.")


def image_pdf(src):
    """One PDF page per TIFF frame. Of an MPO photo only the main image is used."""
    target = Path("scan.pdf")
    # From a path, Pillow maps an uncompressed TIFF and then loses its orientation.
    with src.open("rb") as f, Image.open(f) as img:
        frames = getattr(img, "n_frames", 1)
        if frames > 1 and img.format not in ("TIFF", "MPO"):
            raise ValueError("Mehrteiliges Bild. Bitte einzeln importieren.")
        if img.format == "TIFF" and frames > MAX_PAGES:
            raise ValueError("Bild mit mehr als 200 Seiten.")
        pages = ImageSequence.Iterator(img) if img.format == "TIFF" else [img]
        for number, frame in enumerate(pages):
            scale = (OCR_PIXELS / (frame.width * frame.height)) ** 0.5
            if frame.width * frame.height > Image.MAX_IMAGE_PIXELS:
                # JPEG can be decoded at half size. Other formats ignore this.
                frame.draft("RGB", (frame.width // 2, frame.height // 2))
            if frame.width * frame.height > Image.MAX_IMAGE_PIXELS:
                raise ValueError("Zu großes Bild.")
            page = ImageOps.exif_transpose(frame)
            if page.mode.startswith("I"):
                # Converting 16 bit directly would turn everything above 255 white.
                page = page.convert("I").point(lambda v: v * (1 / 257)).convert("L")
            clear = page.has_transparency_data
            # Bilevel scans stay bilevel. As JPEG a long fax would exceed the file size limit.
            if page.mode != "1" or scale < 1 or clear:
                page = page.convert("RGBA" if clear else "RGB")
            if scale < 1:
                fit = min(1, (OCR_PIXELS / (page.width * page.height)) ** 0.5)
                page.thumbnail((int(page.width * fit), int(page.height * fit)))
            if clear:
                sheet = Image.new("RGB", page.size, "white")
                sheet.paste(page, mask=page.getchannel("A"))
                page = sheet
            jpeg = {} if page.mode == "1" else {"quality": 95}
            # A long receipt or screenshot has to stay below the page size limit.
            resolution = max(300, max(page.size) * 72 / 2990)
            try:
                page.save(target, "PDF", resolution=resolution, append=number > 0, **jpeg)
            except OSError as exc:
                if exc.errno != errno.EFBIG:
                    raise
                raise ValueError("Bilddatei zu groß für die Vorschau. Bitte aufteilen.") from None
    return target


def need(program, name):
    if not shutil.which(program):
        raise ValueError(f"Zusatzprogramm fehlt auf dem Server: {name}. Original bleibt erhalten.")


def heif_photo(src):
    need("heif-convert", "heif-convert für HEIC-Fotos")
    # Unlike PNG, a JPEG can be decoded at a reduced size.
    subprocess.run(["heif-convert", "-q", "95", src.name, "photo.jpg"], check=True, timeout=60)
    if not Path("photo.jpg").is_file() or len(list(Path(".").glob("photo*.jpg"))) != 1:
        raise ValueError("Mehrere Bilder im HEIF-Container. Bitte einzeln prüfen.")
    return Path("photo.jpg")


def inspect():
    """Which of our own previews lie the wrong way? The search asks this, nothing is changed."""
    found = {}
    for path in sorted(Path(".").glob("look-*.jpg")):
        with Image.open(path, formats=["JPEG"]) as image:
            dpi = max(70, round(max(image.size) / 11.7))
        turn, sure = direction(path.read_bytes(), dpi)
        if turn:
            found[path.stem.removeprefix("look-")] = [turn, sure]
    Path("turned.json").write_text(json.dumps(found))


# The owner has turned these pages. The recognition must not turn them back.
UPRIGHT = "Papermind-Ausrichtung: "


def compose(plan):
    """Copy whole pages into new files. Refuse the result if a page looks different."""
    groups = json.loads(plan.read_text())
    sources = {}
    for doc in {sheet[0] for group in groups for sheet in group}:
        sources[doc] = pdf.open(f"in-{doc}.pdf")
        if sources[doc].needs_pass:
            raise ValueError("Passwortgeschütztes PDF. Entsperrte Kopie erforderlich.")
    for k, group in enumerate(groups, 1):
        with pdf.open() as new:
            for doc, number, turn in group:
                new.insert_pdf(sources[doc], from_page=number - 1, to_page=number - 1)
                for page in (new[-1], sources[doc][number - 1]):
                    page.set_rotation((page.rotation + (turn or 0)) % 360)
            upright = [str(n) for n, (*_, turn) in enumerate(group, 1) if turn is not None]
            if upright:
                new.set_metadata({"keywords": UPRIGHT + ",".join(upright)})
            new.save(f"out-{k}.pdf", garbage=3, deflate=True)
        with pdf.open(f"out-{k}.pdf") as check:
            if len(check) != len(group) or any(
                page.get_pixmap(dpi=50).digest != sources[doc][number - 1].get_pixmap(dpi=50).digest
                for page, (doc, number, _) in zip(check, group)
            ):
                raise ValueError("Die Blätter ließen sich nicht unverändert übernehmen.")


def pdf_date(value):
    """D:20240501103000+02'00' as 2024-05-01T10:30:00+02:00."""
    m = re.match(r"(?:D:)?(\d{4})(\d\d)(\d\d)(?:(\d\d)(\d\d)(\d\d)?)?(.*)", value or "")
    if not m:
        return ""
    day = "-".join(m.group(1, 2, 3))
    if not m[4]:
        return day
    zone = re.match(r"([+-])(\d\d)'?(\d\d)?", m[7])
    offset = f"{zone[1]}{zone[2]}:{zone[3] or '00'}" if zone else ""
    return f"{day}T{m[4]}:{m[5]}:{m[6] or '00'}" + ("+00:00" if m[7][:1] == "Z" else offset)


def exif_date(value, offset=""):
    m = re.match(r"(\d{4}):(\d\d):(\d\d) (\d\d:\d\d:\d\d)", str(value or ""))
    if not m:
        return ""
    zone = re.fullmatch(r"[+-]\d\d:\d\d", str(offset or "").strip(" \0"))
    return "-".join(m.group(1, 2, 3)) + "T" + m[4] + (zone[0] if zone else "")


def file_dates(src):
    """When the file was made and last changed, according to the file itself."""
    if src.suffix == ".pdf":
        with pdf.open(src) as doc:
            info = doc.metadata or {}
        return pdf_date(info.get("creationDate")), pdf_date(info.get("modDate"))
    if src.suffix in (".heic", ".heif"):
        src = heif_photo(src)
    if src.suffix in (".jpeg", ".jpg", ".png", ".tif", ".tiff"):
        with Image.open(src) as image:
            exif = image.getexif()
        photo = exif.get_ifd(0x8769)
        return exif_date(photo.get(0x9003), photo.get(0x9011)), exif_date(
            exif.get(0x0132), photo.get(0x9010)
        )
    if src.suffix in (".docx", ".xlsx", ".odt", ".ods"):
        import zipfile

        name = "meta.xml" if src.suffix in (".odt", ".ods") else "docProps/core.xml"
        with zipfile.ZipFile(src) as parts, parts.open(name) as f:
            text = f.read(1024**2).decode("utf-8", "replace")
        return tuple(
            m[1] + m[2].replace("Z", "+00:00") if m else ""
            for m in (
                re.search(rf"<{tag}\b[^>]*>(\d{{4}}-\d\d-\d\dT[\d:]{{8}})[.\d]*(Z?)", text)
                for tag in made_and_changed(src.suffix)
            )
        )
    if src.suffix == ".eml":
        from email.parser import BytesHeaderParser
        from email.utils import parsedate_to_datetime

        with src.open("rb") as f:
            return parsedate_to_datetime(BytesHeaderParser().parse(f)["date"]).isoformat(), ""
    return "", ""


def made_and_changed(suffix):
    if suffix in (".odt", ".ods"):
        return "meta:creation-date", "dc:date"
    return "dcterms:created", "dcterms:modified"


def run():
    # A recognised copy can be larger than the scan. The room grows with the size of the input.
    size = (
        sum(p.stat().st_size for p in Path.cwd().glob("*.pdf")) or Path(sys.argv[1]).stat().st_size
    )
    resource.setrlimit(resource.RLIMIT_FSIZE, (max(256 * 1024**2, 3 * size),) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (240, ocr_timeout(MAX_PAGES)))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (2500 * 1024**2,) * 2)
    src = Path(sys.argv[1])
    if sys.argv[2:3] == ["compose"]:
        compose(src)
        return
    if sys.argv[2:3] == ["inspect"]:
        inspect()
        return
    if sys.argv[2:3] == ["dates"]:
        Path("dates.json").write_text(json.dumps(dict(zip(("made", "altered"), file_dates(src)))))
        return
    if src.suffix == ".eml":
        unpack = sys.argv[2:3] == ["unpack"]
        text = mail_parts(src, unpack)
        if unpack:
            return
        src = render_text(text)
    if src.suffix == ".txt":
        if src.stat().st_size > 4_000_000:
            raise ValueError("Textdatei zu groß.")
        raw = src.read_bytes()
        try:
            text = raw.decode(
                "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            )
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
        if chr(0) in text or not text.strip():
            raise ValueError("Keine lesbare Textdatei.")
        src = render_text(text)
    if src.suffix in (".heic", ".heif"):
        src = heif_photo(src)
    if src.suffix in (".docx", ".doc", ".xls", ".xlsx", ".odt", ".ods"):
        if sys.platform != "linux":
            raise ValueError("Office-Vorschau nur im isolierten Linux-Archiv verfügbar.")
        need("/usr/bin/libreoffice", "LibreOffice für Office-Dateien")
        profile = (Path.cwd() / "office").as_uri()
        subprocess.run(
            [
                "/usr/bin/libreoffice",
                "-env:UserInstallation=" + profile,
                "--headless",
                "--nologo",
                "--norestore",
                "--nodefault",
                "--nofirststartwizard",
                "--convert-to",
                "pdf",
                "--outdir",
                ".",
                src.name,
            ],
            check=True,
            timeout=100,
        )
        converted = src.with_suffix(".pdf")
        if converted.is_symlink() or not converted.is_file():
            raise ValueError("Office-Dokument nicht konvertierbar.")
        converted.rename("scan.pdf")
        src = Path("scan.pdf")
    if src.suffix in (".jpeg", ".jpg", ".png", ".tif", ".tiff"):
        src = image_pdf(src)
    if src.suffix != ".pdf":
        raise ValueError("Vorschau für dieses Format nicht verfügbar. Original bleibt erhalten.")
    original = pdf.open(src)
    if original.needs_pass:
        raise ValueError("Passwortgeschütztes PDF. Entsperrte Kopie erforderlich.")
    if not original.is_pdf or not 1 <= len(original) <= MAX_PAGES:
        raise ValueError("Kein gültiges PDF mit 1 bis 200 Seiten.")
    for page in original:
        if max(page.rect.width, page.rect.height) > 3000 or page.rect.is_empty:
            raise ValueError("Ungültige Seitengröße.")
    if len(sys.argv) > 2 and sys.argv[2] == "check":
        if original.is_repaired:
            raise ValueError("PDF ist unvollständig oder reparaturbedürftig.")
        return
    if sys.argv[2:3] == ["filter"]:
        apply_decisions(original)
        return
    # Only the sandbox opens the PDF. The supervisor needs just the validated count.
    Path("page-count").write_text(str(len(original)), encoding="ascii")
    resource.setrlimit(resource.RLIMIT_CPU, (ocr_timeout(len(original)),) * 2)
    scans = []
    mixed = []
    for page in original:
        text = page.get_text().strip()
        if not text or text.count("�") > max(1, len(text) * 0.02):
            scans.append(page.number + 1)
        elif any(
            pdf.Rect(info["bbox"]).get_area() > page.rect.get_area() * 0.04
            for info in page.get_image_info()
        ) and not any(span["type"] == 3 for span in page.get_texttrace()):
            # Hidden text (type 3) comes from an earlier recognition, which a new one would discard.
            mixed.append(page.number + 1)
    current = src
    # Corrections of the owner. They count from the pages of the original.
    edits = Path("edits.json")
    edits = json.loads(edits.read_text()) if edits.exists() else {"turns": {}, "hidden": []}
    turns = {int(n): turn for n, turn in edits["turns"].items() if int(n) <= len(original)}
    hidden = set(edits["hidden"])
    if len(hidden & set(range(1, len(original) + 1))) == len(original):
        hidden = set()
    scans, mixed = ([n for n in numbers if n not in hidden] for numbers in (scans, mixed))
    digital = [
        n for n, turn in turns.items() if turn and n not in hidden and n not in scans + mixed
    ]
    keywords = (original.metadata or {}).get("keywords") or ""
    upright = set(keywords[len(UPRIGHT) :].split(",")) if keywords.startswith(UPRIGHT) else set()
    rotations = {}
    turned = set()
    if scans or mixed or digital:
        # Normalize /Rotate before OCR so the rasterizer and text layer agree.
        with pdf.open(src) as aligned:
            changed = False
            if aligned.is_form_pdf is not False:
                # Turning a page would leave fields and signatures behind. The original keeps them.
                aligned.bake(annots=False)
                changed = True
            for number in digital:
                page = aligned[number - 1]
                rotations[number] = turns[number]
                page.set_rotation((page.rotation + turns[number]) % 360)
                changed = True
            for number in scans + mixed:
                page = aligned[number - 1]
                if number in turns:
                    turn, sure = turns[number], True
                else:
                    turn, sure = (0, False) if str(number) in upright else orientation(page)
                if turn and not sure:
                    turned.add(number)
                elif turn:
                    rotations[number] = turn
                    page.set_rotation((page.rotation + turn) % 360)
                    changed = True
                if page.rotation:
                    page.remove_rotation()
                    changed = True
            if changed:
                current = Path("aligned.pdf")
                aligned.save(current)
    late = set()
    for pages, mode in [(scans, "force"), (mixed, "redo")]:
        if not pages:
            continue
        target = Path(mode + ".pdf")
        args = [
            sys.executable,
            "-I",
            "-m",
            "ocrmypdf",
            "-l",
            "deu+eng",
            "--mode",
            mode,
            "--pages",
            ",".join(map(str, pages)),
            "-j",
            "1",
            "--rasterizer",
            "pypdfium",
            "--output-type",
            "pdf",
            "--optimize",
            "0",
            "--tesseract-timeout",
            "60",
            "--no-progress-bar",
            "--max-image-mpixels",
            "48",
            # Only affects this copy.
            "--invalidate-digital-signatures",
        ]
        if mode == "force":
            args.append("--deskew")
        result, skipped = run_ocr([*args, str(current), str(target)], pages)
        late |= skipped
        if result is None:
            continue
        if result.returncode:
            if os.environ.get("ARCHIV_DEBUG") == "1":
                sys.stderr.buffer.write(result.stderr[-1800:])
            raise ValueError("OCR fehlgeschlagen. Tesseract, Sprachdateien und PDF prüfen.")
        current = target
    if current != src or src.name == "scan.pdf":
        current.rename("ocr.pdf")
        current = Path("ocr.pdf")
    doc = pdf.open(current)
    if len(doc) != len(original):
        raise ValueError("Abweichende Seitenzahl nach OCR.")
    keep = [n for n in range(len(doc)) if n + 1 not in hidden]
    if len(doc) > 1 and sys.argv[2:] == ["scanner"] and not original.is_repaired:
        # Check the original raster too: OCR deskew may have clipped marginal notes.
        selected = [
            n
            for n in keep
            if n + 1 in late or doc[n].get_text().strip() or not blank_scan(original[n])
        ]
        if selected and len(selected) < len(keep):
            keep = selected
    if len(doc) > 1 and sys.argv[2:] == ["review"] and not original.is_repaired:
        for idx in keep:
            if idx + 1 not in late and not doc[idx].get_text().strip():
                candidate(original[idx], idx + 1)
    result = []
    for new_number, idx in enumerate(keep, 1):
        page = doc[idx]
        number = page.number + 1
        # Sorting positioned OCR words can drop entire lines in some PDF renderers.
        text = "\n".join(line.rstrip() for line in page.get_text().splitlines()).strip()
        if number in mixed and len(text) < len(original[number - 1].get_text().strip()) * 0.75:
            raise ValueError("Digitaler Text auf Mischseite unvollständig.")
        warning = ""
        if number in late:
            warning = LATE
        elif not text:
            warning = "Kein lesbarer Text"
        elif text.count("�") > max(1, len(text) * 0.02):
            warning = "Auffällige Zeichen"
        elif number in turned:
            warning = "Seite vermutlich gedreht"
        if len(text) > 300000:
            raise ValueError("Zu viel Text auf einer Seite.")
        source = "OCR" if number in scans else ("Digital + OCR" if number in mixed else "Digital")
        if number in rotations:
            by = "von Hand" if number in turns else "automatisch"
            source += f" · {by} um {rotations[number]}° gedreht"
        if len(keep) != len(doc):
            source += f" · Originalseite {number} von {len(doc)}"
            source += removed_note(n + 1 for n in range(len(doc)) if n not in keep)
        result.append({"number": new_number, "text": text, "warning": warning, "source": source})
        scale = min(2.5, 1600 / max(page.rect.width, page.rect.height))
        pix = page.get_pixmap(matrix=pdf.Matrix(scale, scale), alpha=False)
        pix.save(f"{new_number}.jpg", jpg_quality=84)
    if len(keep) != len(doc):
        doc.select(keep)
        doc.save("filtered.pdf", garbage=3)
        doc.close()
        with pdf.open("filtered.pdf") as check:
            if len(check) != len(result) or any(
                "\n".join(line.rstrip() for line in page.get_text().splitlines()).strip()
                != row["text"]
                for page, row in zip(check, result)
            ):
                raise ValueError("Seitenprüfung nach Leerseitenfilter fehlgeschlagen.")
        os.replace("filtered.pdf", "ocr.pdf")
        Path("removed.json").write_text(
            json.dumps([i + 1 for i in range(len(original)) if i not in keep])
        )
    Path("pages.json").write_text(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 - sandbox boundary
        if os.environ.get("ARCHIV_DEBUG") == "1":
            import traceback

            traceback.print_exc()
        if isinstance(exc, subprocess.TimeoutExpired):
            msg = "Zeitlimit bei der Dateiumwandlung erreicht. Das Original ist gespeichert."
        else:
            msg = str(exc) if type(exc) is ValueError else "Datei beschädigt oder nicht lesbar."
        Path("error.txt").write_text(msg[:250])
        sys.exit(1)
