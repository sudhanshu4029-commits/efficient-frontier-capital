"""Devil's advocate: argues against a view. A strong case cuts an AI view's confidence. A human
view is never changed; its counter-case is stored and shown."""

import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from efc.db import transaction
from efc.llm import generate
from efc.views.schema import Source, View, new_id
from efc.views.store import save_view

CUT = {"strong": 0.5, "moderate": 0.75, "weak": 1.0}
PROMPT = Path(__file__).parent / "prompts" / "advocate.md"


class _Draft(BaseModel):
    counter_case: str = Field(min_length=1, max_length=1000)
    strength: Literal["weak", "moderate", "strong"]
    source_numbers: list[int] = []


class Challenge(BaseModel):
    view_id: str
    counter_case: str
    strength: Literal["weak", "moderate", "strong"]
    sources: list[Source]


def challenge(view: View) -> Challenge:
    """Raises LLMUnavailable when no model answers; the caller carries on without a challenge."""
    brief = view.model_dump(
        mode="json",
        include={
            "kind",
            "long",
            "short",
            "q",
            "horizon_months",
            "confidence",
            "p_hit",
            "rationale",
        },
    )
    brief["sources"] = [
        {"number": i, "title": s.title, "quote": s.quote} for i, s in enumerate(view.sources, 1)
    ]
    body = f"<view>\n{json.dumps(brief, ensure_ascii=False, indent=1)}\n</view>"
    ask = [{"role": "user", "content": body}]
    d = generate("advocate", PROMPT.read_text(encoding="utf-8"), ask, _Draft)
    cited = [view.sources[i - 1] for i in d.source_numbers if 1 <= i <= len(view.sources)]
    return Challenge(
        view_id=view.id, counter_case=d.counter_case, strength=d.strength, sources=cited
    )


def apply_challenge(con, view: View, ch: Challenge) -> View:
    """Record the challenge and return the view to use. A cut AI view is a new view that supersedes
    the original, so both stay on record."""
    with transaction(con):
        if not con.execute("select 1 from views where id = ?", [view.id]).fetchall():
            save_view(con, view)
        con.execute(
            "insert into challenges values (?, ?, ?, ?, ?)",
            [
                ch.view_id,
                ch.counter_case,
                ch.strength,
                json.dumps([s.model_dump(mode="json") for s in ch.sources]),
                datetime.now(),
            ],
        )
        if view.source_type != "ai" or CUT[ch.strength] == 1.0:
            return view
        cut = view.model_copy(
            update={
                "id": new_id(),
                "confidence": view.confidence * CUT[ch.strength],
                "supersedes": view.id,
            }
        )
        save_view(con, cut)
        return cut
