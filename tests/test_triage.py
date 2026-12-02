from datetime import datetime

import pytest

from efc.db import connect
from efc.desks.intake import RawItem
from efc.desks.triage import run_triage, triage

NOW = datetime(2026, 12, 2, 12)


def _item(title, url="u"):
    return RawItem("nse", url, title, "TCS", NOW, NOW)


@pytest.mark.parametrize(("title", "rule"), [
    ("TCS Limited | Board Meeting Intimation: to consider and approve the Financial Results", "board_meeting_intimation"),
    ("TCS Limited | Trading Window: Closure of Trading Window", "trading_window"),
    ("TCS Limited | Copy of Newspaper Publication: results advertisement", "newspaper_publication"),
    ("TCS Ltd (532540) | Newspaper Advertisement Of The Notice To Shareholders", "newspaper_publication"),
    ("TCS Limited | Analysts/Institutional Investor Meet/Con. Call Updates: schedule of meeting", "investor_meet_schedule"),
    ("JSW Steel Ltd (500228) | Intimation of schedule of Analyst/Institutional Investor Meeting.", "investor_meet_schedule"),
    ("TCS Limited | Loss of Share Certificates: duplicate issue", "share_certificates"),
    ("TCS Ltd | Issue of Duplicate Share Certificate", "share_certificates"),
    ("Infosys Share Price Highlights: Infosys Stock Price History", "price_page"),
    ("Stocks to watch: Tata Steel, APL Apollo, Paytm", "price_page"),
    ("HDFC Bank Ltd (500180) | Certificate of interest payment in ISIN - INE040A08427", "debt_servicing"),
    ("Canara Bank (532483) | Credit Confirmation of Annual Interest Payment", "debt_servicing"),
    ("Tata Steel Ltd | Redemption of Commercial Paper (''CP'') of Tata Steel Limited", "debt_servicing"),
    ("X | Confirmation of Redemption/Payment of Interest and Principal: X Limited", "debt_servicing"),
    ("X | Security Cover Certificate: Beacon Trusteeship", "debt_servicing"),
    ("Shriram Finance Ltd | Certificate under Regulations 74(5) of SEBI (Depositories Participants)", "depository_certificate"),
    ("Avenue Supermarts Ltd | Allotment of equity shares under Avenue Supermarts Limited ESOP Scheme 2023", "employee_shares"),
    ("Samvardhana Motherson | Sale or disposal-XBRL: disposal of a unit", "xbrl_copy"),
    ("TCS Limited | Financial Results: duplicate copy of filing made on 1 Dec", "duplicate_filing"),
])
def test_drop_rules(title, rule):
    r = triage(_item(title))
    assert (r.keep, r.reason) == (False, rule)


@pytest.mark.parametrize("title", [
    "TCS Limited | Financial Results: results for the quarter ended 30 September",
    "TCS Limited | Outcome of Board Meeting: approved buyback",
    "L&T | Bagging/Receiving of orders/contracts: large order",
    "TCS Limited | Analysts/Institutional Investor Meet/Con. Call Updates: transcript of the earnings call",
    "Credit Rating: Vodafone Idea Limited has informed the Exchange about a credit rating upgrade",
    "X Finance | Default in payment of interest on non-convertible debentures",
    "X Finance | Delay in repayment: interest payment due on 1 December not made",
    "X | Outcome of Board Meeting: approved financial results, buyback and grant of options under ESOP",
    "Canara Bank | Updates: raising of capital through Tier II bonds",
])
def test_material_items_are_kept(title):
    assert triage(_item(title)).keep


def test_xbrl_file_is_dropped_whatever_its_title():
    r = triage(_item("L&T | Bagging/Receiving of orders/contracts (Sub-para 4-Para B): order", "https://nsearchives.nseindia.com/corporate/xbrl/REG30_1.xml"))
    assert (r.keep, r.reason) == (False, "xbrl_copy")


def test_run_logs_both_outcomes(tmp_path):
    con = connect(tmp_path / "t.duckdb")
    for url, title in (("a", "TCS Limited | Trading Window: closure"), ("b", "TCS Limited | Financial Results: Q2")):
        con.execute("insert into events_raw values (?, 'nse', ?, 'TCS', ?, ?, 'p', 'new', NULL)", [url, title, NOW, NOW])
    assert [i.url for i in run_triage(con)] == ["b"]
    assert con.execute("select url, status, reason from events_raw order by url").fetchall() == [
        ("a", "dropped", "trading_window"), ("b", "kept", "no drop rule matched")]
    assert run_triage(con) == []  # each item is judged once
