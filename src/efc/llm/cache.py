"""Response cache in DuckDB, keyed by everything that shapes the answer."""

import hashlib
import json
from datetime import datetime


def cache_key(provider: str, model: str, system: str, messages: list[dict],
              schema: dict | None, prompt_version: str) -> str:
    blob = json.dumps([provider, model, system, messages, schema, prompt_version],
                      sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def get(con, key: str) -> str | None:
    row = con.execute("select text from llm_cache where key = ?", [key]).fetchone()
    return row[0] if row else None


def put(con, key: str, provider: str, model: str, text: str, tin: int, tout: int) -> None:
    con.execute("insert or replace into llm_cache values (?, ?, ?, ?, ?, ?, ?)",
                [key, provider, model, text, tin, tout, datetime.now()])
