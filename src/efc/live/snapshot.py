"""Canonical JSON snapshot of a live book (private; only its hash is published)."""

import hashlib
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

from efc import DISCLAIMER
from efc.config import ROOT, get_settings


def params_hash(settings=None) -> str:
    from efc.data.load import MIN_COVERAGE
    from efc.portfolio import optimiser, strategy_b

    s = settings or get_settings()
    blob = {"limits": s.limits.model_dump(), "tau": s.tau, "window": s.window_months,
            "min_obs": s.min_obs_months, "costs": s.costs.model_dump(), "nav": s.nav_inr,
            "cash_buffer": s.cash_buffer, "lambda_floor": strategy_b.LAMBDA_FLOOR,
            "prescreen": optimiser.PRESCREEN, "relax_order": optimiser.RELAX_ORDER,
            "covariance": "ledoit_wolf_unbalanced_v2", "month_flag": 0.50, "daily_flag": 0.35,
            "turnover": "calendar_month_budget_quarter_a_week", "min_coverage": MIN_COVERAGE}
    return hashlib.sha256(json.dumps(blob, sort_keys=True).encode()).hexdigest()


def code_sha() -> str:
    if os.environ.get("EFC_GIT_SHA"):
        return os.environ["EFC_GIT_SHA"]
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _r(x: float) -> float:
    return round(float(x), 10)


def snapshot(con, book: str, ts: datetime, out_dir: Path | None = None,
             weights: dict | None = None, extra: dict | None = None) -> Path:
    s = get_settings()
    out_dir = out_dir or s.path(s.live_dir) / "snapshots"
    last = con.execute("select max(date) from cash where book = ?", [book]).fetchall()[0][0]
    pos, cash, nav = {}, float(s.nav_inr), float(s.nav_inr)
    if last is not None:
        pos = dict(con.execute("select symbol, qty from positions where book = ? and date = ?",
                               [book, last]).fetchall())
        cash = con.execute("select cash_inr from cash where book = ? and date = ?",
                           [book, last]).fetchall()[0][0]
        nav = con.execute("select nav_inr from nav where book = ? and date = ?",
                          [book, last]).fetchall()[0][0]
    doc = {"disclaimer": DISCLAIMER, "book": book, "ts": ts.isoformat(timespec="seconds"),
           "weights": {k: _r(v) for k, v in sorted((weights or {}).items())},
           "positions": {k: int(v) for k, v in sorted(pos.items())},
           "positions_date": str(last) if last else None, "cash": _r(cash), "nav": _r(nav),
           "params_hash": params_hash(s), "code_sha": code_sha(), **(extra or {})}
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"{book}_{ts:%Y-%m-%d}.json"
    with p.open("x", encoding="utf-8", newline="\n") as f:  # never overwrite a snapshot
        f.write(json.dumps(doc, sort_keys=True, separators=(",", ":")))
    return p
