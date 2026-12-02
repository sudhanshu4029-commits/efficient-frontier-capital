"""Usage log: one row per real provider call."""

from datetime import datetime


def record(con, tier: str, provider: str, model: str, tin: int, tout: int,
           latency_ms: float, ok: bool, error: str | None = None) -> None:
    con.execute("insert into llm_usage values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [datetime.now(), tier, provider, model, tin, tout, latency_ms, 0.0, ok, error])


def month_tokens(con, year: int, month: int) -> int:
    """Claude tokens this month. Local models are free and don't count."""
    return con.execute(
        "select coalesce(sum(input_tokens + output_tokens), 0) from llm_usage "
        "where year(ts) = ? and month(ts) = ? and provider <> 'ollama'",
        [year, month]).fetchone()[0]
