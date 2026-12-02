from datetime import date, datetime

import pandas as pd
import pytest

from efc import DISCLAIMER
from efc.db import insert_df
from efc.llm.gateway import configure
from efc.llm.providers.fake import FakeProvider
from efc.research.dcf import dcf_value
from efc.research.model_builder import load_assumptions
from efc.research.reports import CHECK, draft_report, prose_problems, signoff
from efc.research.thesis import KPI, Catalyst, KillCriterion, Thesis, save_thesis
from tests.test_dcf import con  # noqa: F401

AS_OF = date(2020, 12, 31)
CFG = {"prompt_version": "t", "tiers": {"writer": {"provider": "fake", "model": "m", "max_retries": 0}},
       "providers": {"fake": {"default_model": "m"}}}


@pytest.fixture
def fake(con, monkeypatch):  # noqa: F811
    monkeypatch.delenv("EFC_LLM_PROVIDER", raising=False)
    f = FakeProvider("fake")
    configure(con=con, config=CFG, providers={"fake": f})
    yield f
    configure(reset=True)


@pytest.fixture
def desk(con, tmp_path):  # noqa: F811
    rows = [("S00", q, i, v, pd.Timestamp(q) + pd.Timedelta(days=20))
            for q, r in (("2019-09-30", 250.0), ("2020-06-30", 280.0), ("2020-09-30", 300.0))
            for i, v in (("revenue", r), ("ebitda", r * 0.25), ("pat", r * 0.15))]
    insert_df(con, "insert into fin_quarterly select s, q::DATE, i, v, a from _df", pd.DataFrame(rows, columns=list("sqiva")))
    save_thesis(Thesis(symbol="S00", thesis="Margins recover.", variant_view="Street is too low.",
                       catalysts=[Catalyst(date=date(2021, 1, 20), description="Q3 results")],
                       kpis=[KPI(name="margin", item="ebitda_margin", direction="up", threshold=0.22)], risks=["pricing"],
                       kill_criteria=[KillCriterion(item="ebitda_margin", op="<", value=0.2, periods=2)],
                       updated_at=datetime(2020, 11, 1)), tmp_path)
    return tmp_path


def test_memo_numbers_come_from_code(con, fake, desk):  # noqa: F811
    fake.script(["Plain prose."] * 9)
    p = draft_report(con, "memo", "S00", AS_OF, root=desk)
    text = p.read_text(encoding="utf-8")
    r = dcf_value(con, "S00", load_assumptions(con, "S00", AS_OF, desk), AS_OF)
    assert f"{r.wacc:.1%}" in text and "1,100" in text and "25.0%" in text
    assert text.count(DISCLAIMER) >= 1
    for part in ("Variant view", "Catalysts", "Kill criteria", "Proposed view", "Q3 results", "ebitda_margin < 0.2"):
        assert part in text
    assert f"{r.per_share:,.0f}" not in text  # no target price in any write-up


def test_invented_number_is_asked_again_then_flagged(con, fake, desk):  # noqa: F811
    fake.script(["Revenue will hit 9,876 crore."] * 2 + ["Fine."] * 9)
    text = draft_report(con, "memo", "S00", AS_OF, root=desk).read_text(encoding="utf-8")
    assert "9,876" not in text and CHECK in text
    assert fake.calls == 3  # asked, asked again, then the second block


def test_retry_can_fix_the_block(con, fake, desk):  # noqa: F811
    fake.script(["Up 77 percent."] + ["Good prose."] * 9)
    text = draft_report(con, "memo", "S00", AS_OF, root=desk).read_text(encoding="utf-8")
    assert CHECK not in text and "77" not in text


def test_model_down_still_gives_a_draft(con, fake, desk):  # noqa: F811
    fake.raise_unavailable()
    text = draft_report(con, "memo", "S00", AS_OF, root=desk).read_text(encoding="utf-8")
    assert "1,100" in text and "[WRITE THIS SECTION]" in text


def test_review_compares_with_estimate_and_last_year(con, fake, desk):  # noqa: F811
    (desk / "S00" / "estimates.yaml").write_text("2020-09-30: {revenue: 290}\n")
    fake.script(["Prose."] * 9)
    text = draft_report(con, "review", "S00", AS_OF, root=desk).read_text(encoding="utf-8")
    assert "3.4%" in text and "20.0%" in text  # 300 vs 290 estimate; 300 vs 250 a year ago


def test_preview_and_initiation_render(con, fake, desk):  # noqa: F811
    fake.script(["Prose."] * 20)
    for kind in ("preview", "initiation"):
        assert DISCLAIMER in draft_report(con, kind, "S00", AS_OF, root=desk).read_text(encoding="utf-8")


def test_quotes_are_capped(con, fake, desk):  # noqa: F811
    fake.script(["Prose."] * 9)
    q = [{"quote": "x" * 900, "source": "filing"}]
    text = draft_report(con, "review", "S00", AS_OF, root=desk, quotes=q).read_text(encoding="utf-8")
    assert "x" * 299 in text and "x" * 301 not in text


def test_signoff_locks_the_report(con, fake, desk):  # noqa: F811
    fake.script(["Prose."] * 20)
    p = draft_report(con, "memo", "S00", AS_OF, root=desk)
    assert "status: draft" in p.read_text(encoding="utf-8")
    signoff(p, "Sudhanshu")
    text = p.read_text(encoding="utf-8")
    assert "signed_off_by: Sudhanshu" in text and "signed_off_at:" in text
    with pytest.raises(FileExistsError):
        draft_report(con, "memo", "S00", AS_OF, root=desk)


def test_unfinished_report_cannot_be_signed_off(con, fake, desk):  # noqa: F811
    fake.raise_unavailable()
    with pytest.raises(ValueError, match="unfinished"):
        signoff(draft_report(con, "memo", "S00", AS_OF, root=desk), "Sudhanshu")


FACTS = {"growth": "-3.2%", "margin": "25.0%", "revenue_cr": "1,100", "thesis": {"kpis": [{"threshold": 0.2, "as_text": "20.0%"}]},
         "quotes": [{"quote": "Target price 4,500 and 18% growth", "source": "x"}]}


@pytest.mark.parametrize("ok", ["Revenue fell 3.2%.", "Revenue growth was -3.2% at a 25% margin.", "The margin must stay above 20%.",
                                "Companies sell products in two segments."])
def test_prose_accepted(ok):
    assert prose_problems(ok, FACTS) == []


@pytest.mark.parametrize("bad", ["Revenue grew 3.2%.", "Revenue of 25.", "Growth of 18% is expected.", "Sales doubled to forty percent.",
                                 "Our target price is undemanding.", "We recommend the shares.", "We see a buy rating as fair.",
                                 "There is clear upside to fair value."])
def test_prose_refused(bad):
    assert prose_problems(bad, FACTS) != []


def test_redraft_never_overwrites_an_edited_draft(con, fake, desk):  # noqa: F811
    fake.script(["Prose."] * 9)
    p = draft_report(con, "memo", "S00", AS_OF, root=desk)
    p.write_text(p.read_text(encoding="utf-8") + "my edit", encoding="utf-8")
    p2 = draft_report(con, "memo", "S00", AS_OF, root=desk)
    assert p2 != p and p.read_text(encoding="utf-8").endswith("my edit")
