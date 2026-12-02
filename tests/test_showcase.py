import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from efc import DISCLAIMER
from efc.config import ROOT
from efc.interfaces import showcase, store
from efc.research.thesis import load_coverage
from tests.test_app_smoke import PAGES, ai_view, dbs, texts  # noqa: F401  (dbs is a fixture)
from tests.test_walkforward import SYMS, build

TODAY = date(2021, 3, 30)  # the fixture ends on 31 Dec 2020: its last day is inside the three months
CUT = date(2020, 12, 30)
SECRET = ["Margins are rising", "Margin was raised", "https://x/1", "Orders may slow", "[Filing]", '"Filing"']


def names_in(text: str) -> list[str]:
    real = [*SYMS, *(s for v in load_coverage().values() for s in v)]
    return [s for s in real if re.search(rf"(?<![\w-]){re.escape(s)}(?![\w-])", text)]


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("EFC_SHOWCASE", "1")
    monkeypatch.setattr(showcase, "today", lambda: TODAY)


def test_frame_drops_recent_rows_and_masks_names():
    df = pd.DataFrame({"d": pd.to_datetime(["2020-12-30", "2020-12-31", "2020-06-01"]), "s": ["TCS", "INFY", "INFY"], "x": [1, 2, 3]})
    alias = {"TCS": "IT-2", "INFY": "IT-1"}
    out = showcase.showcase_frame(df, ["s"], "d", alias=alias, on=TODAY)
    assert out["s"].tolist() == ["IT-2", "IT-1"] and out["x"].tolist() == [1, 3]
    assert df["s"].tolist() == ["TCS", "INFY", "INFY"]  # the input is untouched


def test_a_name_without_an_alias_is_hidden_not_shown():
    df = pd.DataFrame({"d": [date(2020, 1, 1)], "s": ["NEWCO"]})
    assert showcase.showcase_frame(df, ["s"], "d", alias={}, on=TODAY)["s"].tolist() == ["hidden"]


def test_aliases_are_stable_and_do_not_follow_the_alphabet(tmp_path):
    f = tmp_path / "a.json"
    sectors = {f"N{i:02d}": "IT" for i in range(30)}
    a = showcase.aliases(sectors, f)
    assert set(a.values()) == {f"IT-{i}" for i in range(1, 31)}
    assert [a[s] for s in sorted(a)] != [f"IT-{i}" for i in range(1, 31)]
    b = showcase.aliases(sectors | {"AAA": "IT", "BNK": "FIN"}, f)
    assert {k: b[k] for k in a} == a and b["AAA"] == "IT-31" and b["BNK"] == "FIN-1"


@pytest.fixture
def masked(dbs, tmp_path):  # noqa: F811
    p = tmp_path / "m.duckdb"
    showcase.build(dbs / "live.duckdb", p, TODAY, tmp_path / "a.json")
    return p


def test_masked_database_holds_no_real_name_no_private_text_and_nothing_recent(masked):
    con = store.open_read_only(masked)
    dated = 0
    for (t,) in con.execute("select table_name from information_schema.tables where table_schema = 'main'").fetchall():
        df = con.execute(f'select * from "{t}"').df()
        if len(df) == 0:
            continue
        text = [c for c in df.columns if not (pd.api.types.is_numeric_dtype(df[c]) or pd.api.types.is_datetime64_any_dtype(df[c]))]
        blob = " ".join(str(x) for c in text for x in df[c].map(str).unique())
        assert names_in(blob) == [], t
        assert not [s for s in SECRET if s in blob], t
        for c in ("date", "cycle_date", "fill_date", "month_end", "decision_ts"):
            if c in df:
                assert pd.to_datetime(df[c]).max().date() <= CUT, (t, c)
                dated += 1
    assert dated >= 6
    assert con.execute("select count(*) from prices_daily").fetchall()[0][0] > 1000


def test_returns_survive_the_masking(masked, dbs, tmp_path):  # noqa: F811
    a = json.loads((tmp_path / "a.json").read_text())
    q = "select ret from returns_monthly where symbol = ? and month_end = '2019-06-30'"
    real = store.open_read_only(dbs / "live.duckdb").execute(q, ["S03"]).fetchall()
    assert store.open_read_only(masked).execute(q, [a["S03"]]).fetchall() == real


def everything_shown(at) -> str:
    """All text, every table, every menu and every chart on the page."""
    parts = [texts(at)]
    parts += [d.value.to_csv() for d in at.dataframe]
    parts += [" ".join(map(str, s.options)) for s in [*at.selectbox, *at.multiselect]]
    parts += [f"{m.label} {m.value}" for m in at.metric] + [e.label for e in at.expander]
    parts += [c.proto.spec for c in at.get("plotly_chart")]
    return " ".join(parts)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.stem)
def test_no_page_shows_a_real_name_or_private_text(page, on, dbs, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("EFC_APP_DB", str(dbs / "live.duckdb"))
    monkeypatch.setenv("EFC_REPORTS_DIR", str(tmp_path))
    (tmp_path / "ic").mkdir()
    (tmp_path / "ic" / "2020-12-30.md").write_text("Memo: bought S03 and TCS", encoding="utf-8")
    at = AppTest.from_file(str(page), default_timeout=120).run()
    assert not at.exception, [e.value for e in at.exception]
    shown = everything_shown(at)
    assert names_in(shown) == []
    assert not [s for s in SECRET if s in shown]
    assert DISCLAIMER in shown and showcase.BANNER in shown


def test_views_cannot_be_saved_from_showcase_mode(on):
    with pytest.raises(ValueError, match="showcase"):
        store.save_human_view({})


def test_export_writes_masked_dated_charts_with_the_disclaimer(on, dbs, tmp_path, monkeypatch):  # noqa: F811
    figs = {}
    monkeypatch.setattr(showcase, "_write_pngs", lambda f, ps: figs.update(zip([p.name for p in ps], f, strict=True)))
    paths = pd.DataFrame({"window": "2012-2026", "book": ["A", "B"] * 2, "month_end": pd.to_datetime(["2020-11-30"] * 2 + ["2020-12-31"] * 2),
                          "nav_net": [1.0, 1.1, 1.2, 1.3]})
    monkeypatch.setenv("EFC_APP_DB", str(dbs / "live.duckdb"))
    out = showcase.export(tmp_path / "out", paths)
    assert len(out) >= 4 and all(p.suffix == ".png" for p in out)
    for name, fig in figs.items():
        blob = fig.to_json()
        assert names_in(blob) == [], name
        assert DISCLAIMER in blob and showcase.BANNER in blob, name
        for tr in fig.data:
            for x in tr.x if tr.x is not None else []:
                if isinstance(x, (datetime, pd.Timestamp)):
                    assert x.date() <= CUT, name
    growth = figs["backtest_growth.png"]
    assert all(pd.to_datetime(t.x).max().date() <= CUT for t in growth.data)


def test_exports_and_aliases_are_never_committed():
    ignored = (Path(ROOT) / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "/exports/" in ignored and "/data/" in ignored


def test_recent_views_are_left_out(tmp_path):
    from efc.views.store import save_view

    con = build(tmp_path / "v.duckdb")
    save_view(con, ai_view(as_of=datetime(2020, 12, 31, 9, 0)))
    save_view(con, ai_view(as_of=datetime(2020, 12, 30, 23, 0) - timedelta(days=1)))
    con.close()
    showcase.build(tmp_path / "v.duckdb", tmp_path / "m.duckdb", TODAY, tmp_path / "a.json")
    assert store.open_read_only(tmp_path / "m.duckdb").execute("select count(*) from views").fetchall() == [(1,)]
