import json
import re
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from efc.db import connect, insert_df
from efc.desks.analyst import analyst_views
from efc.desks.masking import build_mapping, mask, unmask
from efc.llm.gateway import configure
from efc.llm.providers.fake import FakeProvider
from efc.views.store import active_views

T = datetime(2026, 12, 2, 9)
NAMES = {"TCS": "Tata Consultancy Services Ltd.", "INFY": "Infosys Ltd.", "HCLTECH": "HCL Technologies Ltd.",
         "WIPRO": "Wipro Ltd.", "ITC": "ITC Ltd.", "M&M": "Mahindra & Mahindra Ltd."}
ALIASES = {"HCLTECH": ["HCLTech"], "ITC": ["ITC"]}
FIXTURES = [
    "Tata Consultancy Services Limited posted results on 12 October 2023 for FY2024.",
    "TCS and Infosys Ltd won deals in Q2 FY24; Wipro lost one on 2023-07-13.",
    "HCLTech raised guidance in July 2023, HCL Technologies said. ITC was flat in 2022-23.",
    "Between 01/04/2022 and March 31, 2023 INFY's margin rose from 21.5% to 22.0%.",
    "Mahindra and Mahindra (M&M) sold 52,310 units in Nov'23 and 2,019 units abroad in CY2022.",
]
CFG = {"prompt_version": "p1", "tiers": {"analyst": {"provider": "fake", "model": "m9", "max_retries": 0}},
       "providers": {"fake": {"default_model": "m9"}}}


@pytest.mark.parametrize("text", FIXTURES)
def test_masked_text_has_no_names_or_years(text):
    m = build_mapping(text, NAMES, ALIASES)
    out = mask(text, m)
    assert not re.search(r"\b(19|20)\d\d\b", out)
    assert not re.search(r"tata|tcs|infosys|infy|wipro|hcl|\bitc\b|mahindra|m&m", out, re.I)
    assert unmask(out, m) == text


def test_masking_keeps_ordinary_numbers():
    text = "Revenue of 2,019 crore and 52,310 units, up 21.5%."
    assert mask(text, build_mapping(text, NAMES, ALIASES)) == text


@pytest.fixture
def con(tmp_path):
    c = connect(tmp_path / "a.duckdb")
    for s, n in NAMES.items():
        c.execute("insert into universe values (?, ?, 'x', ?, now())", [s, n, "IT" if s not in ("ITC", "M&M") else "OTHER"])
    ev = [("e1", "INFY", "high", T - timedelta(days=3)), ("e2", "WIPRO", "low", T - timedelta(days=3)),
          ("e3", "TCS", "medium", T - timedelta(days=45)), ("e4", "ITC", "high", T - timedelta(days=3)),
          ("e5", "TCS", "high", T + timedelta(days=1))]
    for i, s, m, when in ev:
        c.execute("insert into events values (?, ?, 'guidance_change', ?, 'Guidance raised.', ?, ?, ['https://x/1'], now())",
                  [i, s, m, f"Quote of {i}: Infosys raised guidance in October 2026", when])
    insert_df(c, "insert into fin_quarterly select * from _df", pd.DataFrame(
        [("INFY", date(2026, 9, 30), "revenue", 100.0, pd.Timestamp("2026-10-15")), ("INFY", date(2026, 9, 30), "ebitda", 25.0, pd.Timestamp("2026-10-15"))],
        columns=list("abcde")))
    return c


@pytest.fixture
def fake(con, monkeypatch):
    monkeypatch.delenv("EFC_LLM_PROVIDER", raising=False)
    f = FakeProvider("fake")
    configure(con=con, config=CFG, providers={"fake": f})
    yield f
    configure(reset=True)


def _reply(**kw):
    v = {"kind": "absolute", "long": ["INFY"], "short": [], "q": 0.03, "horizon_months": 3, "confidence": 0.5, "p_hit": 0.6,
         "rationale": "Higher guidance lifts estimates.", "event_ids": ["e1"]} | kw
    return json.dumps({"views": [v]})


def test_view_carries_source_and_model(con, fake):
    fake.script([_reply()])
    (v,) = analyst_views(con, "IT", T, "live")
    assert (v.source_type, v.provider, v.model_id, v.prompt_version, v.analyst) == ("ai", "fake", "m9", "p1", "IT analyst")
    assert v.sources[0].url == "https://x/1" and v.sources[0].quote.startswith("Quote of e1") and v.as_of == T
    assert active_views(con, T, {"ai"}) == []  # saving waits for the checks


def test_only_recent_material_events_of_the_sector_are_shown(con, fake):
    fake.script([_reply()])
    analyst_views(con, "IT", T, "live")
    prompt = str(fake.last_messages)
    assert "e1" in prompt and all(x not in prompt for x in ("Quote of e2", "Quote of e3", "Quote of e4", "Quote of e5"))
    assert "25.0%" in prompt  # latest filed quarter


def test_unsourced_or_foreign_views_are_dropped(con, fake):
    for bad in ({"event_ids": []}, {"event_ids": ["e9"]}, {"long": ["ITC"]}, {"long": ["WIPRO"]}):
        configure(config=CFG | {"prompt_version": str(bad)})
        fake.script([_reply(**bad)])
        assert analyst_views(con, "IT", T, "live") == []


def test_backtest_prompt_is_masked_and_answer_unmasked(con, fake):
    fake.script([_reply(long=["CO_1"], rationale="CO_1 raised guidance in D_1.")])
    (v,) = analyst_views(con, "IT", T, "backtest")
    prompt = str(fake.last_messages)
    assert not re.search(r"infosys|infy|2026", prompt, re.I) and "CO_1" in prompt
    assert v.long == ["INFY"] and "CO_1" not in v.rationale and v.sources[0].url == "https://x/1"


def test_model_down_is_logged_not_raised(con, fake):
    fake.raise_unavailable()
    assert analyst_views(con, "IT", T, "live") == []
    assert con.execute("select status from audit_log where step = 'analyst'").fetchall() == [("llm_unavailable",)]


def test_no_material_events_means_no_call(con, fake):
    assert analyst_views(con, "POWER", T, "live") == [] and fake.calls == 0
