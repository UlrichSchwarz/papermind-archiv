"""What keeps documents in the inbox, grouped by what the owner can do about it.

A document may have several causes. It then counts for each of them, because each one has to go.
"""

from . import intake, refile, sheets, stains, twins
from .processing import CONFLICT, LATE

# In the order in which they are shown. The text of the notice tells the cause.
NOTICES = {
    "unread": stains.NO_TEXT,
    "conflict": CONFLICT,
    "turned": stains.TURNED,
    "several": sheets.SEVERAL,
    "late": LATE,
    "twins": twins.NOTICE,
    "number": twins.KNOWN,
}
# The verdict on the proposal of the AI.
VERDICTS = {
    "text": "unread",
    "conflict": "conflict",
    "content": "doubt",
    "uncertain": "doubt",
    "excerpt": "long",
    "kind": "kind",
    "duplicate": "twins",
}
ORDER = (
    "failed",
    "unread",
    "conflict",
    "turned",
    "several",
    "doubt",
    "long",
    "kind",
    "late",
    "twins",
    "number",
    "held",
    "other",
)


def causes(d, verdict):
    found = {key for key, notice in NOTICES.items() if notice in d["warning"]}
    if d["job"] == "error":
        found.add("failed")
    elif verdict in VERDICTS and not (verdict == "text" and found):
        found.add(VERDICTS[verdict])
    if d["state"] == "held":
        found.add("held")
    return found or {"other"}


def groups(db, reviews):
    """The documents for each cause, and how many are still being read."""
    rows = db.execute(
        f"""SELECT d.id,d.state,d.warning,j.state job FROM documents d JOIN jobs j ON j.doc=d.id
        WHERE (d.state!='filed' OR j.state!='done') AND {intake.HERE}"""
    ).fetchall()
    verdicts = reviews(db, [r["id"] for r in rows])
    # A document that is read again gets its place afterwards. Until then, the old one is a guess.
    # The same is true until the AI and the check of its answer had their turn.
    busy = {r["id"] for r in rows if r["job"] in ("queued", "working")}
    busy |= {r[0] for r in db.execute(f"SELECT d.id {refile.WAITING}")}
    busy |= {r[0] for r in db.execute("SELECT doc FROM ai_requests")} & {r["id"] for r in rows}
    found = {}
    for r in rows:
        if r["id"] not in busy:
            for key in causes(r, verdicts.get(r["id"], "")):
                found.setdefault(key, []).append(r["id"])
    return {key: found[key] for key in ORDER if key in found}, len(busy)
