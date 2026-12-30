"""How many tokens the connected AI needed. Only what the service itself reports, no estimates."""

import time
from datetime import datetime

from .filters import ONE, ZONE

DAYS = 30
TABLE = """CREATE TABLE IF NOT EXISTS ai_usage (day TEXT, model TEXT, place TEXT,
requests INTEGER NOT NULL, silent INTEGER NOT NULL, prompt INTEGER NOT NULL,
completion INTEGER NOT NULL, PRIMARY KEY(day,model,place))"""
# Apart from the sums, because an earlier version still writes to that table after a rollback.
LAST = """CREATE TABLE IF NOT EXISTS ai_last (model TEXT, place TEXT, at INTEGER NOT NULL,
PRIMARY KEY(model,place))"""
SUMS = """coalesce(sum(requests),0) requests, coalesce(sum(silent),0) silent,
coalesce(sum(prompt),0) prompt, coalesce(sum(completion),0) completion"""


def count(data):
    """Input and output tokens of one answer, or None. Not every service reports them."""
    found = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(found, dict):
        return None
    values = [found.get(k) for k in ("prompt_tokens", "completion_tokens")]
    # The number comes from outside. A wrong one must not spoil the sum.
    if any(type(v) is not int or not 0 <= v <= 10**8 for v in values):
        return None
    return tuple(values)


def add(db, model, place, tokens):
    prompt, completion = tokens or (0, 0)
    db.execute("INSERT OR REPLACE INTO ai_last VALUES (?,?,?)", (model, place, int(time.time())))
    db.execute(
        """INSERT INTO ai_usage VALUES (?,?,?,1,?,?,?) ON CONFLICT(day,model,place) DO UPDATE SET
        requests=requests+1, silent=silent+excluded.silent, prompt=prompt+excluded.prompt,
        completion=completion+excluded.completion""",
        (
            datetime.now(ZONE).date().isoformat(),
            model,
            place,
            int(tokens is None),
            prompt,
            completion,
        ),
    )


def report(db):
    today = datetime.now(ZONE).date()
    first = (today - (DAYS - 1) * ONE).isoformat()

    def since(day):
        return dict(db.execute(f"SELECT {SUMS} FROM ai_usage WHERE day>=?", (day,)).fetchone())

    return {
        "today": since(today.isoformat()),
        "month": since(first),
        "last": db.execute("SELECT max(at) FROM ai_last").fetchone()[0],
        "models": [
            dict(r)
            for r in db.execute(
                f"""SELECT model,place,{SUMS},(SELECT at FROM ai_last l
                WHERE l.model=u.model AND l.place=u.place) last FROM ai_usage u WHERE day>=? GROUP BY model,place
                ORDER BY sum(prompt+completion) DESC,model LIMIT 5""",
                (first,),
            )
        ],
    }
