"""Aggregate archive metrics for the owner. Event details and file names stay out."""

import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from . import releases, twins
from .filters import ONE, ZONE
from .scanner import waiting_scans
from .search import WORK


def load(home):
    disk = shutil.disk_usage(home)
    m = {
        "disk": disk.total,
        "free": disk.free,
        "clock": time.monotonic(),
        "cpu": None,
        "cores": None,
        "memory": None,
        "used": None,
    }
    try:
        # In a Proxmox guest, /proc/stat can include host work. Use cgroup v2.
        cg = Path("/sys/fs/cgroup")
        cpu = dict(line.split() for line in (cg / "cpu.stat").read_text().splitlines())
        cores = len(os.sched_getaffinity(0))
        quota, period = (cg / "cpu.max").read_text().split()
        if quota != "max":
            cores = min(cores, int(quota) / int(period))
        m.update(cores=cores, cpu=int(cpu["usage_usec"]) / 1e6)
        total = int(Path("/proc/meminfo").read_text().splitlines()[0].split()[1]) * 1024
        limit = (cg / "memory.max").read_text().strip()
        if limit != "max":
            total = min(total, int(limit))
        # The kernel frees unused file cache on demand.
        stat = dict(line.split() for line in (cg / "memory.stat").read_text().splitlines())
        used = int((cg / "memory.current").read_text()) - int(stat["inactive_file"])
        m.update(memory=total, used=max(0, used))
    except (OSError, ValueError, KeyError, AttributeError, IndexError):
        pass
    return m


def arrivals(db, today):
    first = today - 59 * ONE
    days = [0] * 60
    # Group by Berlin calendar day, including 23/25-hour DST days.
    for (timestamp,) in db.execute(
        """
        SELECT unixepoch(imported) FROM documents
        WHERE id NOT IN (SELECT doc FROM trash) AND
        julianday(imported) >= julianday(?) - 1 AND julianday(imported) < julianday(?) + 1
        """,
        (first.isoformat(), today.isoformat()),
    ):
        if timestamp is not None:
            index = (datetime.fromtimestamp(timestamp, ZONE).date() - first).days
            if 0 <= index < len(days):
                days[index] += 1
    return [{"day": (first + i * ONE).isoformat(), "count": n} for i, n in enumerate(days)]


def dashboard(store, probe, category, before):
    with store.connect() as db:
        counts = ", ".join(
            f"count(*) FILTER (WHERE {condition}) AS {name}" for name, condition in WORK.items()
        )
        stats = dict(
            db.execute(f"""
            SELECT count(*) total,
            count(*) FILTER (WHERE d.state='filed' AND j.state='done') filed,
            count(*) FILTER (WHERE j.state IN ('queued','working')) busy,
            {counts},
            (SELECT count(*) FROM (SELECT id FROM imports WHERE doc IS NULL AND id IN
             (SELECT max(id) FROM imports GROUP BY source) LIMIT 10)) import_errors,
            (SELECT count(*) FROM document_tags WHERE doc NOT IN (SELECT doc FROM trash)) assignments,
            (SELECT count(DISTINCT tag) FROM document_tags WHERE doc NOT IN (SELECT doc FROM trash)) tags,
            (SELECT count(*) FROM photos_fts WHERE rowid NOT IN (SELECT doc FROM trash)) photos,
            (SELECT count(*) FROM summaries_fts WHERE rowid NOT IN (SELECT doc FROM trash)) summaries,
            (SELECT coalesce(sum(size),0) FROM files WHERE role='original' AND doc NOT IN (SELECT doc FROM trash)) bytes
            FROM documents d JOIN jobs j ON d.id=j.doc WHERE d.id NOT IN (SELECT doc FROM trash)
            """).fetchone()
        )
        stats["import_errors"] += len(waiting_scans(store.db.parent, store.limit()))
        found = twins.overview(db)
        stats["twins"], stats["twins_waiting"] = found["count"], found["waiting"]
        stats["arrivals"] = arrivals(db, datetime.now(ZONE).date())
        stats["types"] = [
            tuple(r)
            for r in db.execute(
                "select kind,count(*) from documents where id not in (select doc from trash) group by kind collate nocase order by 2 desc,1 limit 8"
            )
        ]
        stats["kinds"] = db.execute(
            """select count(distinct kind collate nocase) from documents
            where kind!='' and id not in (select doc from trash)"""
        ).fetchone()[0]
        gone = "SELECT doc FROM trash"
        stats["top_tags"] = [
            tuple(r)
            for r in db.execute(
                f"""SELECT tag,count(*) FROM document_tags WHERE doc NOT IN ({gone})
                GROUP BY tag ORDER BY 2 DESC,1 LIMIT 8"""
            )
        ]
        shown = found["pairs"][:6]
        titles = dict(
            db.execute(
                f"""SELECT id,title FROM documents
                WHERE id IN ({",".join("?" for _ in shown for _ in "ab")})""",
                [doc for pair in shown for doc in pair],
            ).fetchall()
        )
        stats["twin_pairs"] = [(a, b, titles.get(a, ""), titles.get(b, "")) for a, b in shown]
        where = {
            "error": "action in ('Fehler','Verwaistes Original')",
            "user": "actor='Nutzer'",
            "ai": "action like 'KI-%' or action like 'Bildanalyse%'",
            "mcp": "action in ('search_documents','get_document','read_pages','check_connection')",
        }.get(category, "1")
        events = [
            dict(r)
            for r in db.execute(
                f"""select id,at,doc,action,case when actor in ('Archiv','Nutzer') then actor else 'MCP' end actor
        from events where ({where}) and (?=0 or id<?) order by id desc limit 11""",
                (before, before),
            )
        ]
    batch = None
    folder = store.home.parent / "ki-dokumente"
    if probe and (folder / "ziel").is_file():
        try:
            target = int((folder / "ziel").read_text())
            times = [
                f.stat().st_mtime for f in (folder / "resultate").glob("*.json") if f.stem.isdigit()
            ]
            batch = {
                "total": target,
                "done": len(times),
                "age": round(time.time() - max(times)) if times else None,
                "recent": sum(t >= time.time() - 600 for t in times),
                "applied": (folder / "uebernommen").is_file(),
            }
        except (OSError, ValueError):
            pass
    return {
        "load": load(store.home),
        "stats": stats,
        "events": events[:10],
        "more": len(events) > 10,
        "batch": batch,
    }


def pdfa_summary(store):
    """Match the latest archival candidate per document against local validation evidence."""
    import json

    try:
        report = json.loads((store.db.parents[1] / "pdfa-results.json").read_bytes())
        if not isinstance(report, dict):
            report = {}
    except (OSError, ValueError):
        report = {}
    with store.connect() as db:
        rows = db.execute("""
        WITH candidates AS (
          SELECT f.doc,f.sha,f.role,row_number() OVER (
            PARTITION BY f.doc ORDER BY CASE f.role WHEN 'pdfa' THEN 0
            WHEN 'archive' THEN 1 WHEN 'ocr' THEN 2 ELSE 3 END) AS position
          FROM files f JOIN documents d ON d.id=f.doc
          WHERE f.role IN ('pdfa','archive') OR (f.role='ocr' AND f.version=d.version)
            OR (f.role='original' AND d.ext='.pdf')
        ), checked AS (
          SELECT DISTINCT doc FROM events WHERE action='PDF/A-2b-Kopie geprüft'
        )
        SELECT c.sha,c.role,checked.doc IS NOT NULL,
          (coalesce(d.warning,'') LIKE '%passwort%' OR coalesce(d.warning,'') LIKE '%geschützt%')
        FROM documents d LEFT JOIN candidates c ON c.doc=d.id AND c.position=1
        LEFT JOIN checked ON checked.doc=d.id""").fetchall()
        retry = db.execute(
            "select count(*) from settings where key like 'pdfa_retry/%'"
        ).fetchone()[0]
    counts = {
        "passed": 0,
        "failed": 0,
        "protected": 0,
        "missing": 0,
        "unknown": 0,
        "retry": retry,
        "total": len(rows),
    }
    for sha, role, verified, protected in rows:
        result = report.get(sha)
        if not sha:
            key = "missing"
        elif result == "FAIL":
            key = "failed"
        elif result == "PASS" or (role == "pdfa" and verified):
            key = "passed"
        else:
            key = "protected" if protected else "unknown"
        counts[key] += 1
    return counts


UPDATES = Path("/var/lib/papermind-update")


def updates(folder):
    """Report of the update program that install.sh sets up. Missing on every other system."""
    import json
    import re

    pattern = r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}"
    try:
        data = json.loads((folder / "status.json").read_bytes())
        report = {
            "installed": data.get("installed", ""),
            "latest": data.get("latest", ""),
            "checked": int(data.get("checked", 0)),
            "error": str(data.get("error", ""))[:300],
            "pending": str(data.get("pending", ""))[:300],
            "kept": [str(name)[:80] for name in data.get("kept", [])][:8],
            "history": [
                {"version": h["version"], "state": str(h["state"])[:30], "at": int(h["at"])}
                for h in data.get("history", [])[:6]
            ],
            # A search that was killed must not look busy forever.
            "requested": any((folder / "request" / n).exists() for n in ("install", "check"))
            or 0 <= time.time() - int(data.get("searching", 0)) < 300,
        }
        versions = [report["installed"], report["latest"]] + [
            h["version"] for h in report["history"]
        ]
        if not all(v == "" or re.fullmatch(pattern, v) for v in versions):
            return None
        return report
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def request_update(action, folder=UPDATES):
    """Leave a wish. The update program decides alone which version it installs."""
    if releases.container and action == "check":
        releases.container.search()
        return
    if updates(folder) is None:
        raise ValueError(
            "Auf diesem Server ist die Aktualisierung im Dashboard nicht eingerichtet."
        )
    (folder / "request" / action).touch(mode=0o600)


def operations(store, source=Path("/run/papermind-status/operations.json"), folder=UPDATES):
    """Only numeric observations and tightly restricted state values reach the UI."""
    own = releases.container.report() if releases.container else updates(folder)
    return {"pdfa": pdfa_summary(store), "host": host_status(source), "updates": own}


def host_status(source=Path("/run/papermind-status/operations.json")):
    """Read only the local host evidence. Never start a release search or inspect PDF files."""
    import json
    import re

    try:
        if source.stat().st_size > 16384:
            return None
        data = json.loads(source.read_bytes())

        def number(n):
            if type(n) is not int or not 0 <= n < 2**53:
                raise ValueError
            return n

        host = {
            key: number(data[key]) for key in ("at", "queued", "keycheck", "restore") if key in data
        }
        host["stale"] = not -60 <= time.time() - host["at"] <= 240
        for key in (
            "daily_timer",
            "drill_timer",
            "drill_error",
            "keys_timer",
            "update_timer",
            "daily_error",
            "keys_error",
            "update_error",
            "safety_error",
            "storage_error",
        ):
            value = data.get(key, False)
            if type(value) is not bool:
                raise ValueError
            host[key] = value
        for key in ("daily", "safety"):
            if data.get(key):
                host[key] = {k: number(data[key][k]) for k in ("at", "size", "count", "checked")}
        kit = data.get("keykit")
        if isinstance(kit, dict):
            host["keykit"] = {k: number(kit.get(k, 0)) for k in ("checked", "tested", "count")}
        drill = data.get("drill")
        if isinstance(drill, dict):
            try:
                state = drill["state"]
                phase = drill["phase"]
                if state not in ("ok", "running", "failed") or phase not in (
                    "prepare",
                    "restore",
                    "boot",
                    "web",
                    "cleanup",
                    "complete",
                ):
                    raise ValueError
                info = {
                    k: number(drill[k])
                    for k in ("start", "backup", "end", "documents", "files", "last")
                    if k in drill
                }
                info["automatic"] = drill.get("automatic") is True
                if state == "ok" and (
                    phase != "complete"
                    or not info["documents"]
                    or not info["files"]
                    or info["end"] < info["start"]
                    or (
                        info["automatic"]
                        and not info["start"] - 60 <= info["backup"] <= info["end"] + 60
                    )
                    or (not info["automatic"] and info["backup"] > info["start"] + 60)
                ):
                    raise ValueError
                if state == "running" and time.time() - info["start"] > 10800:
                    state = "interrupted"
                if re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}", drill.get("version", "")):
                    info["version"] = drill["version"]
                host["drill"] = {**info, "state": state, "phase": phase}
            except (TypeError, ValueError, KeyError):
                host["drill"] = {"state": "invalid"}
        host["history"] = []
        for item in data["history"][:6]:
            if re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}", item["version"]) and item[
                "state"
            ] in (
                "queued",
                "waiting-idle",
                "preflight",
                "backup",
                "backup-verified",
                "installing",
                "rolled-back",
                "install-failed",
                "preflight-rejected",
                "installed",
                "failed",
                "rejected",
            ):
                host["history"].append(
                    {"at": number(item["at"]), "version": item["version"], "state": item["state"]}
                )
        return host
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
