"""View storage. A saved view never changes; an edit is a new view that supersedes the old one."""

import json
from datetime import datetime
from pathlib import Path

import yaml

from efc.db import transaction
from efc.live.calendar import now_ist
from efc.views.schema import View

COLS = (
    "id, kind, long, short, q, horizon_months, confidence, p_hit, rationale, sources, as_of, "
    "source_type, analyst, model_id, provider, prompt_version, status, supersedes"
)
LOCKED = ("id", "as_of", "source_type", "status", "model_id", "provider", "prompt_version")


def row_to_view(row) -> View:
    d = dict(zip(COLS.split(", "), row, strict=True))
    return View(**(d | {"sources": json.loads(d["sources"])}))


def get_view(con, view_id: str) -> View:
    rows = con.execute(f"select {COLS} from views where id = ?", [view_id]).fetchall()
    if not rows:
        raise ValueError(f"no view {view_id}")
    return row_to_view(rows[0])


def save_view(con, v: View) -> str:
    if con.execute("select 1 from views where id = ?", [v.id]).fetchall():
        raise ValueError(f"view {v.id} exists and is immutable; save a new one with `supersedes`")
    if v.supersedes:
        get_view(con, v.supersedes)
    d = v.model_dump(mode="json") | {"as_of": v.as_of}
    d["sources"] = json.dumps(d["sources"])
    cols = COLS.split(", ")
    with transaction(con):
        con.execute(
            f"insert into views ({COLS}, needs_review, created_at) "
            f"values ({', '.join('?' * len(cols))}, false, ?)",
            [*[d[c] for c in cols], datetime.now()],
        )
        if v.supersedes:
            con.execute("update views set status = 'superseded' where id = ?", [v.supersedes])
    return v.id


def active_views(con, as_of: datetime, source_types: set[str]) -> list[View]:
    """Views in force at as_of: entered by then, not yet superseded then, horizon still running."""
    rows = con.execute(
        f"""select {COLS} from views v
        where as_of <= ? and source_type in (select unnest(?::VARCHAR[]))
          and status in ('active', 'superseded')
          and as_of + to_months(horizon_months) > ?
          and not exists (select 1 from views n where n.supersedes = v.id and n.as_of <= ?)
        order by as_of, id""",
        [as_of, sorted(source_types), as_of, as_of],
    ).fetchall()
    return [row_to_view(r) for r in rows]


def enter_human_view(
    con, raw: dict, analyst: str = "Sudhanshu", now: datetime | None = None
) -> str:
    """Save a person's view. The timestamp is the moment of entry and can't be supplied."""
    given = [k for k in LOCKED if k in raw]
    if given:
        raise ValueError(f"these fields are set by the system, remove them: {', '.join(given)}")
    v = View(**({"analyst": analyst} | raw), as_of=now or now_ist(), source_type="human")
    known = {r[0] for r in con.execute("select symbol from universe").fetchall()}
    unknown = sorted({*v.long, *v.short} - known)
    if unknown:
        raise ValueError(f"not in the Nifty 100 universe: {', '.join(unknown)}")
    return save_view(con, v)


def add_human_view(con, path: Path, analyst: str = "Sudhanshu", now: datetime | None = None) -> str:
    """Enter a view from a YAML file."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return enter_human_view(con, raw, analyst, now)
