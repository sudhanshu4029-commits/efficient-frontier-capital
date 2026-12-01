"""Append-only audit log of every step's inputs and outputs."""

import json
from datetime import date, datetime

import duckdb


def log(con: duckdb.DuckDBPyConnection, step: str, cycle_date: date, inputs: dict,
        outputs: dict, status: str) -> None:
    con.execute(
        "insert into audit_log values (?, ?, ?, ?, ?, ?)",
        [datetime.now(), step, cycle_date, json.dumps(inputs, default=str),
         json.dumps(outputs, default=str), status],
    )


def read(con: duckdb.DuckDBPyConnection, step: str | None = None) -> list[dict]:
    sql = "select ts, step, cycle_date, inputs, outputs, status from audit_log"
    rows = con.execute(sql + (" where step = ?" if step else "") + " order by ts",
                       [step] if step else []).fetchall()
    return [dict(ts=r[0], step=r[1], cycle_date=r[2], inputs=json.loads(r[3]),
                 outputs=json.loads(r[4]), status=r[5]) for r in rows]
