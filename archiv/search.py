"""One query implementation for UI and the restricted machine interface."""

import re
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .core import nfkc, norm, refkey, tags

# Keep the dashboard badges and their result sets on identical predicates.
WORK = {
    "errors": "j.state='error'",
    "held": "d.state='held'",
    "untagged": "NOT EXISTS (SELECT 1 FROM document_tags t WHERE t.doc=d.id)",
    "untyped": "d.kind=''",
}


class AgentPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    scope: Literal["individual", "filter", "all"] = "individual"
    level: Literal["metadata", "text"] = "metadata"
    paused: bool = Field(default=False, strict=True)
    kinds: list[Annotated[str, Field(min_length=1, max_length=250)]] = Field(
        default_factory=list, max_length=100
    )
    party: str = Field(default="", max_length=250)
    tag: str = Field(default="", max_length=250)
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def valid_filter(self):
        filtered = bool(self.kinds or self.start or self.end or self.party or self.tag)
        if filtered != (self.scope == "filter") or (
            self.start and self.end and self.start > self.end
        ):
            raise ValueError("Dokumentauswahl prüfen.")
        return self


def agent_record(db, name):
    # Bind rules to the credential, never to a reusable display name.
    row = db.execute(
        """SELECT c.digest,s.value FROM clients c
           LEFT JOIN settings s ON s.key='agent_policy/'||c.digest WHERE c.name=?""",
        (name,),
    ).fetchone()
    if not row:
        raise LookupError
    return row[0], AgentPolicy.model_validate_json(row[1]) if row[1] is not None else AgentPolicy()


def agent_tags(db):
    """Tags that select documents for an agent, including paused ones."""
    policies = [agent_record(db, name)[1] for (name,) in db.execute("SELECT name FROM clients")]
    return {norm(p.tag) for p in policies if p.scope == "filter" and p.tag}


def agent_query(name, policy, *, configured=False):
    """Same selection for preview, search, metadata and reading pages."""
    if policy.paused:
        return "SELECT NULL AS doc,0 AS fulltext WHERE 0", []
    where = ["d.id NOT IN (SELECT doc FROM trash)"]
    params = []
    join = ""
    if policy.scope == "individual":
        join = "JOIN grants g ON g.doc=d.id"
        where.append("g.client=?")
        params.append(name)
        level = "g.fulltext"
    else:
        level = "1" if policy.level == "text" else "0"
        if policy.kinds:
            where.append("d.kind IN (" + ",".join("?" for _ in policy.kinds) + ")")
            params.extend(policy.kinds)
        if policy.party:
            where.append("d.party=?")
            params.append(policy.party)
        if policy.tag:
            where.append("EXISTS(SELECT 1 FROM document_tags t WHERE t.doc=d.id AND t.tag=?)")
            params.append(policy.tag)
        if policy.start or policy.end:
            where.append("date(d.day,'+0 days')=d.day")
        for op, value in ((">=", policy.start), ("<=", policy.end)):
            if value:
                where.append("d.day" + op + "?")
                params.append(value.isoformat())
    # Only the admin's per-document editor also shows pending individual grants.
    if not configured or policy.scope != "individual":
        where.extend(["d.confirmed=1", "d.state='filed'", "j.state='done'"])
    sql = f"""SELECT d.id AS doc,{level} AS fulltext FROM documents d
              JOIN jobs j ON j.doc=d.id {join} WHERE {" AND ".join(where)}"""
    return sql, params


def agent_rights(db, *, doc=None):
    rights, managed = {}, []
    for (name,) in db.execute("SELECT name FROM clients"):
        _, policy = agent_record(db, name)
        if policy.paused or policy.scope != "individual":
            managed.append(name)
        sql, params = agent_query(name, policy, configured=True)
        if doc is not None:
            sql = f"SELECT * FROM ({sql}) WHERE doc=?"
            params.append(doc)
        for i, fulltext in db.execute(sql, params):
            rights.setdefault(i, {})[name] = fulltext
    return rights, managed


def known_label(db, category, value):
    """Stored spelling of a name or its alias. SQLite ignores case for ASCII letters only."""
    row = db.execute(
        """SELECT name FROM labels WHERE category=?1 AND key=coalesce(
        (SELECT key FROM aliases WHERE category=?1 AND alias=?2),?2)""",
        (category, norm(value)),
    ).fetchone()
    return row[0] if row else value


def excerpts(db, places):
    """The words around the hits. Slow, so only what is shown gets them, not every hit."""
    wanted = {}
    for table, column, row, match in places:
        wanted.setdefault((table, column, match), []).append(row)
    found = {}
    for (table, column, match), rows in wanted.items():
        # The plus keeps SQLite from looking up the words once more for every row.
        for row, text in db.execute(
            f"""SELECT rowid,snippet({table},{column},'','',' … ',16) FROM {table}
            WHERE {table} MATCH ? AND +rowid IN ({",".join("?" for _ in rows)})""",
            (match, *rows),
        ):
            found[table, column, row, match] = text[:240]
    return found


def search(
    db,
    q="",
    view="all",
    kind="",
    party="",
    tag="",
    year="",
    start="",
    end="",
    limit=50,
    offset=0,
    client=None,
    imported_range=None,
    sort="",
    login=None,
    management="all",
    focus="",
    extension="",
    after="",
    before="",
    managed_docs=None,
    chosen=None,
):
    predicates = []
    params = []
    if management == "trash" and client is None and login is None:
        predicates.append("d.id IN (SELECT doc FROM trash)")
    else:
        predicates.append("d.id NOT IN (SELECT doc FROM trash)")
    if chosen is not None:
        predicates.append(f"d.id IN ({','.join(str(int(i)) for i in chosen)})")
    if focus:
        if focus not in WORK:
            raise ValueError("Unbekannter Dashboardfilter.")
        predicates.append(WORK[focus])
    if management == "mcp" and managed_docs is None:
        managed_docs = agent_rights(db)[0]
    if management == "shared":
        predicates.append("d.id in (select doc from permissions)")
    if extension:
        predicates.append("d.ext=?")
        params.append("." + extension.lower().lstrip("."))
    if after and before and after > before:
        raise ValueError("Ungültiger Zeitraum.")
    if after:
        predicates.append("d.day>=?")
        params.append(after)
    if before:
        predicates.append("d.day!='' and d.day<=?")
        params.append(before)
    if login is not None:
        predicates.append("d.id IN (SELECT doc FROM permissions WHERE login=?)")
        params.append(login)
    if view == "inbox":
        predicates.append("(d.state!='filed' OR j.state!='done')")
    if view == "photos" and client is None:
        predicates.append("d.id IN (SELECT rowid FROM photos_fts)")
    if view == "summaries" and client is None:
        predicates.append("d.id IN (SELECT rowid FROM summaries_fts)")
    if view == "filed":
        predicates.append("d.state='filed'")
    for col, val in (("kind", kind), ("party", party)):
        if val:
            predicates.append(f"d.{col}=? COLLATE NOCASE")
            params.append(known_label(db, col, val))
    if tag:
        for t in tag if isinstance(tag, list) else [tag]:
            predicates.append(
                "EXISTS(SELECT 1 FROM document_tags WHERE doc=d.id AND tag=? COLLATE NOCASE)"
            )
            params.append(known_label(db, "tag", t))
    if imported_range:
        predicates.extend(
            ["julianday(d.imported)>=julianday(?)", "julianday(d.imported)<julianday(?)"]
        )
        params.extend(imported_range)
    if year:
        predicates.append("substr(day,1,4)=?")
        params.append("" if year == "unknown" else year)
    for op, val in ((">=", start), ("<=", end)):
        if val:
            predicates.append(f"day!='' AND day {op} ?")
            params.append(str(val))
    grant = ""
    if client is not None:
        sql, access_params = agent_query(client, agent_record(db, client)[1])
        grant = f"JOIN ({sql}) g ON g.doc=d.id"
        params = access_params + params
    rights = "g.fulltext" if client is not None else "1"
    # Filtering below preserves insertion order, including across page boundaries.
    ordering = "d.id DESC"
    if sort:
        column = {"day": "d.day", "imported": "julianday(d.imported)"}[sort.split("_")[0]]
        direction = "ASC" if sort.endswith("_asc") else "DESC"
        ordering = f"({column} IS NULL OR {column}='') ASC, {column} {direction}, d.id {direction}"
    rows = db.execute(
        f"""SELECT d.id,d.title,d.party,d.kind,d.day,d.state,d.imported,d.refkey,d.version,
        j.state job,{rights} canread FROM documents d JOIN jobs j ON j.doc=d.id {grant}
        WHERE {" AND ".join(predicates) or "1"} ORDER BY {ordering}""",
        params,
    ).fetchall()
    candidates = {r["id"]: dict(r) for r in rows if management != "mcp" or r["id"] in managed_docs}
    # The index ignores case itself. Lower case would split some letters in two.
    keys = list({w.lower(): w for w in re.findall(r"[^\W_]+", nfkc(q))}.values())[:18]
    if q.strip() and not keys:
        candidates = {}
    # Summaries and photo descriptions are indexed as written, for example with m².
    written = {nfkc(word).lower(): word for word in re.findall(r"[^\W_]+", q)}
    scores = {i: 0 for i in candidates}
    full = {}
    hit = {}
    key = refkey(q)
    exact = {i for i, r in candidates.items() if key and key == r["refkey"]}
    for word in keys:
        match = '"' + word + '"*'
        plain = match + ' OR "' + written.get(word.lower(), word) + '"*'
        seen = set()
        if client is None:
            for table, number in (("summaries_fts", None), ("photos_fts", 1)):
                for (i,) in db.execute(
                    f"SELECT rowid FROM {table} WHERE {table} MATCH ?", (plain,)
                ):
                    if i in candidates:
                        seen.add(i)
                        scores[i] += 5
                        hit[i] = (1, number, (table, 0, i, plain))
        for r in db.execute(
            "SELECT doc,bm25(meta_fts,0,8,6,2) score FROM meta_fts WHERE meta_fts MATCH ?", (match,)
        ):
            i = r[0]
            if i in candidates:
                scores[i] += 10 - r[1]
                seen.add(i)
        for r in db.execute(
            "SELECT doc,number,bm25(pages_fts),rowid FROM pages_fts WHERE pages_fts MATCH ?",
            (match,),
        ):
            i, num, score, row = r
            if i not in candidates or not candidates[i]["canread"]:
                continue
            seen.add(i)
            full[i, num] = full.get((i, num), 0) + 1 - score
            if num is None:
                if i not in hit and client is None:
                    hit[i] = (0, None, ("pages_fts", 2, row, match))
            elif i not in hit or full[i, num] > hit[i][0]:
                hit[i] = (full[i, num], num, ("pages_fts", 2, row, match))
        for i in list(candidates):
            if i not in seen and i not in exact:
                del candidates[i]

    def order(i):
        return (i in exact, scores[i] + hit.get(i, (0,))[0], i)

    result = []
    ordered = list(candidates) if sort else sorted(candidates, key=order, reverse=True)
    shown = ordered[offset : offset + limit]
    texts = excerpts(db, [hit[i][2] for i in shown if i in hit])
    for i in shown:
        d = candidates[i]
        _, number, place = hit.get(i, (0, None, None))
        for field in ("refkey", "canread", "version"):
            del d[field]
        d.update(page=number, snippet=texts.get(place), tags=tags(db, i))
        if view in ("photos", "gallery") and client is None:
            d["thumbnail"] = bool(
                db.execute(
                    """SELECT 1 FROM files f JOIN documents d ON d.id=f.doc
                WHERE f.doc=? AND f.version=d.version AND f.role='preview-1'""",
                    (i,),
                ).fetchone()
            )
        result.append(d)
    return {"items": result, "total": len(candidates)}
