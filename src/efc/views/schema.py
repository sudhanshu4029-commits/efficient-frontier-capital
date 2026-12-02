"""The one schema every view uses, whether a person, an AI desk or a rule wrote it."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from efc.live.calendar import IST

SourceType = Literal["human", "ai", "quant"]


def new_id() -> str:
    return f"v_{uuid.uuid4().hex[:12]}"


class Source(BaseModel):
    url: str
    title: str
    quote: str = Field(min_length=1, max_length=300)
    published_at: datetime

    @field_validator("published_at")
    @classmethod
    def _ist(cls, v: datetime) -> datetime:
        return v.astimezone(IST).replace(tzinfo=None) if v.tzinfo else v


class View(BaseModel):
    id: str = Field(default_factory=new_id)
    kind: Literal["absolute", "relative"]
    long: list[str] = Field(min_length=1)
    short: list[str] = []
    q: float  # excess return over the horizon (relative: long minus short)
    horizon_months: int = Field(default=3, ge=1, le=24)
    confidence: float = Field(ge=0, le=1)  # Idzorek confidence, sizes the view
    p_hit: float = Field(ge=0, le=1)  # probability the view is right, scored later
    rationale: str
    sources: list[Source] = []
    as_of: datetime
    source_type: SourceType
    analyst: str
    model_id: str | None = None
    provider: str | None = None
    prompt_version: str | None = None
    status: Literal["active", "superseded", "rejected", "expired"] = "active"
    supersedes: str | None = None

    @model_validator(mode="after")
    def _consistent(self):
        if self.source_type != "quant" and not self.sources:
            raise ValueError("no source, no view")
        if (self.kind == "relative") != bool(self.short):
            raise ValueError("a relative view needs a short side; an absolute view has none")
        if set(self.long) & set(self.short):
            raise ValueError("a symbol is on both sides")
        late = [s.url for s in self.sources if s.published_at > self.as_of]
        if late:
            raise ValueError(f"source published after the view's as_of: {late}")
        return self
