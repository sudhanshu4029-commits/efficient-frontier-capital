"""A full committee cycle on a copy of the database, to find problems before they are live."""

import shutil
from datetime import timedelta

from efc.config import get_settings
from efc.db import connect, write_lock
from efc.live import alerts
from efc.live.calendar import now_ist
from efc.llm import gateway


def rehearse(ai: bool = True) -> str:
    from efc.cio.cycle import BOOKS, run_cycle
    from efc.cio.steps import prepare_ai
    from efc.desks.events import process_events
    from efc.desks.ic_memo import ic_memo
    from efc.desks.intake import BSEAnnouncements, NSEAnnouncements, RssNews, intake
    from efc.desks.triage import run_triage

    s = get_settings()
    root = s.path(s.raw_dir).parent / "rehearsal" / f"{now_ist():%Y%m%d_%H%M%S}"
    root.mkdir(parents=True)
    db = s.path(s.db_path)
    with write_lock(wait_s=150):
        shutil.copy(db, root / "copy.duckdb")
    con = connect(root / "copy.duckdb")
    gateway.configure(con=con)
    day, lines = now_ist().date(), []
    alerts.muted = True
    try:
        books = BOOKS if ai else tuple(b for b in BOOKS if b not in ("E", "HE"))
        if ai:
            feeds = [NSEAnnouncements(), BSEAnnouncements(), RssNews()]
            intake(con, feeds, now_ist() - timedelta(days=7), root)
            run_triage(con)
            n = process_events(con)
            ok = prepare_ai(con, day, now_ist, sources=[])
            lines.append(f"events: {n}, every model call answered: {ok}")
        r = run_cycle(con, day, books, snap_dir=root / "snapshots", sources=[])
        lines.append(f"books: {r.per_book_status}")
        lines.append(f"memo: {ic_memo(con, day, root)}")
    finally:
        alerts.muted = False
        gateway.configure(reset=True)
        con.close()
    return "\n".join(lines)
