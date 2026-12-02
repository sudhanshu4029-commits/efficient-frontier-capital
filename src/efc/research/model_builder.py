"""Company model workbook with live formulas. Blue cells are the analyst's assumptions; everything
else is computed in the sheet. Private: written under research/private/ (git-ignored)."""

from datetime import date
from pathlib import Path

import yaml
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter as col

from efc import DISCLAIMER
from efc.config import ROOT
from efc.research.dcf import SHIFTS, YEARS, Assumptions, dcf_value

PRIVATE = ROOT / "research" / "private"
BLUE, BOLD = Font(color="000000FF"), Font(bold=True)
HIST = [
    "revenue",
    "ebitda",
    "depreciation",
    "interest",
    "other_income",
    "pbt",
    "tax",
    "pat",
    "cfo",
    "capex",
    "equity",
    "total_liabilities",
    "total_assets",
    "net_debt",
    "shares_out",
]
SCENARIOS = ("bear", "base", "bull")


def _historicals(wb, con, symbol, as_of):
    ws = wb.create_sheet("Historicals")
    df = (
        con.execute(
            "select fy, item, value_inr_cr v from fin_annual where symbol = ? and as_of <= ?",
            [symbol, as_of],
        )
        .df()
        .pivot(index="item", columns="fy", values="v")
    )
    df = df[df.columns[-10:]]
    ws.append(["Rs crore", *map(int, df.columns)])
    for item in HIST:
        if item in df.index:
            ws.append([item, *[None if v != v else float(v) for v in df.loc[item]]])
    rows = {ws.cell(r, 1).value: r for r in range(2, ws.max_row + 1)}
    for name, num, den in (
        ("ebitda margin", "ebitda", "revenue"),
        ("return on equity", "pat", "equity"),
        ("cash conversion", "cfo", "pat"),
    ):
        if num in rows and den in rows:
            ws.append(
                [
                    name,
                    *[
                        f"={col(c)}{rows[num]}/{col(c)}{rows[den]}"
                        for c in range(2, len(df.columns) + 2)
                    ],
                ]
            )


def _assumptions(wb, a: Assumptions, inp: dict) -> None:
    """Column B onward. Rows are referenced by number in the other sheets."""
    ws = wb.create_sheet("Assumptions")
    b = inp["base"]
    ws.append(["Blue = analyst input", *[f"year {t}" for t in range(1, YEARS + 1)]])  # 1
    ws.append(["revenue growth", *a.rev_growth])  # 2
    ws.append(["EBITDA margin", *a.ebitda_margin])  # 3
    for label, v in (
        ("tax rate", a.tax_rate),
        ("capex % revenue", a.capex_pct_rev),  # 4, 5
        ("working capital % extra revenue", a.nwc_pct_rev),  # 6
        ("depreciation % revenue", a.dep_pct_rev),  # 7
        ("terminal growth", a.terminal_g),
        ("cost of debt", a.kd),  # 8, 9
        ("target debt / equity", a.target_de),  # 10
        ("other assets counted (Rs cr)", a.other_assets_cr),
    ):  # 11
        ws.append([label, v])
    for r in range(2, 12):
        for c in range(2, YEARS + 2 if r < 4 else 3):
            ws.cell(r, c).font = BLUE
    for label, v in (
        ("beta (60-month SCL)", inp["beta"]),
        ("risk-free rate", inp["rf"]),  # 12, 13
        ("equity risk premium", inp["erp"]),
        ("base revenue (Rs cr)", b.revenue),  # 14-15
        ("net debt (Rs cr)", b.net_debt),
        ("shares (crore)", b.shares_cr),
    ):  # 16, 17
        ws.append([label, v])
    ws.append([])  # 18
    ws.append(["scenario shift", "growth", "EBITDA margin", "terminal growth"])  # 19
    for s in SCENARIOS:  # 20-22
        ws.append([s, *SHIFTS[s]])
        for c in range(2, 5):
            ws.cell(ws.max_row, c).font = BLUE
    ws.column_dimensions["A"].width = 34


def _projections(wb) -> dict[str, int]:
    """One block per scenario. Returns the first row of each block."""
    ws = wb.create_sheet("Projections")
    first, A = {}, "Assumptions!"
    for n, s in enumerate(SCENARIOS):
        top, sh = 1 + n * 11, 20 + n
        first[s] = top
        ws.cell(top, 1, f"{s} (Rs crore)").font = BOLD
        names = [
            "revenue",
            "EBITDA",
            "depreciation",
            "tax on EBIT",
            "capex",
            "extra working capital",
            "FCFF",
            "discount factor",
            "present value",
        ]
        for i, name in enumerate(names, start=1):
            ws.cell(top + i, 1, name)
        ws.cell(top, 2, "base year")
        ws.cell(top + 1, 2, f"={A}$B$15")
        for t in range(1, YEARS + 1):
            c, p, y = col(t + 2), col(t + 1), col(t + 1)
            ws.cell(top, t + 2, f"year {t}")
            r = top
            for i, f in enumerate(
                [
                    f"={p}{r + 1}*(1+{A}{y}$2+{A}$B${sh})",
                    f"={c}{r + 1}*({A}{y}$3+{A}$C${sh})",
                    f"={c}{r + 1}*{A}$B$7",
                    f"=({c}{r + 2}-{c}{r + 3})*{A}$B$4",
                    f"={c}{r + 1}*{A}$B$5",
                    f"=({c}{r + 1}-{p}{r + 1})*{A}$B$6",
                    f"={c}{r + 2}-{c}{r + 4}-{c}{r + 5}-{c}{r + 6}",
                    f"=1/(1+DCF!$B$6)^{t}",
                    f"={c}{r + 7}*{c}{r + 8}",
                ],
                start=1,
            ):
                ws.cell(r + i, t + 2, f)
    ws.column_dimensions["A"].width = 26
    return first


def _dcf(wb, first: dict[str, int]) -> None:
    ws, A, last = wb.create_sheet("DCF"), "Assumptions!", col(YEARS + 2)
    ws.append(["", *SCENARIOS])  # 1
    rows = {
        "cost of equity": lambda s, c: f"={A}$B$13+{A}$B$12*{A}$B$14",  # 2
        "equity weight": lambda s, c: f"=1/(1+{A}$B$10)",  # 3
        "after-tax cost of debt": lambda s, c: f"={A}$B$9*(1-{A}$B$4)",  # 4
        "terminal growth": lambda s, c: f"={A}$B$8+{A}$D${20 + SCENARIOS.index(s)}",  # 5
        "wacc": lambda s, c: f"={c}3*{c}2+(1-{c}3)*{c}4",  # 6
        "PV of five years": lambda s, c: f"=SUM(Projections!C{first[s] + 9}:{last}{first[s] + 9})",
        "PV of terminal value": lambda s, c: (
            f"=Projections!{last}{first[s] + 7}*(1+{c}5)/({c}6-{c}5)"
            f"*Projections!{last}{first[s] + 8}"
        ),  # 8
        "enterprise value": lambda s, c: f"={c}7+{c}8",  # 9
        "equity value": lambda s, c: f"={c}9-{A}$B$16+{A}$B$11",  # 10
        "value per share (Rs)": lambda s, c: f"={c}10/{A}$B$17",  # 11
        "terminal value share of EV": lambda s, c: f"={c}8/{c}9",
    }
    for label, f in rows.items():
        ws.append([label, *[f(s, col(i + 2)) for i, s in enumerate(SCENARIOS)]])
    ws.column_dimensions["A"].width = 28


def _peers(wb, con, symbol, as_of) -> None:
    ws = wb.create_sheet("Peers")
    ws.append(
        [
            "symbol",
            "price (Rs)",
            "shares (cr)",
            "net debt",
            "EBITDA",
            "PAT",
            "market cap (cr)",
            "P/E",
            "EV/EBITDA",
        ]
    )
    peers = con.execute(
        """
        with last as (select symbol, max(fy) fy from fin_annual where as_of <= ? group by symbol),
        f as (select a.symbol, a.item, a.value_inr_cr v from fin_annual a
              join last using (symbol, fy)),
        px as (select symbol, last(close order by date) p from prices_daily where date <= ?
               group by symbol),
        sh as (select symbol, last(shares order by as_of) n from shares_outstanding group by symbol)
        select u.symbol, px.p, sh.n / 1e7, max(case when item = 'net_debt' then v end),
               max(case when item = 'ebitda' then v end), max(case when item = 'pat' then v end)
        from universe u left join px using (symbol) left join sh using (symbol)
        left join f using (symbol)
        where u.sector = (select sector from universe where symbol = ?)
        group by u.symbol, px.p, sh.n order by u.symbol = ? desc, u.symbol
    """,
        [as_of, as_of, symbol, symbol],
    ).fetchall()
    for r, row in enumerate(peers, start=2):
        have = row[5] is not None
        ws.append(
            [
                *row,
                f"=B{r}*C{r}",
                f"=G{r}/F{r}" if have else "no fundamentals loaded",
                f"=(G{r}+D{r})/E{r}" if have else None,
            ]
        )


def _scenarios(wb, con, symbol, as_of) -> None:
    ws = wb.create_sheet("Scenarios")
    price = con.execute(
        "select last(close order by date) from prices_daily where symbol = ? and date <= ?",
        [symbol, as_of],
    ).fetchall()[0][0]
    ws.append(["last price (Rs)", price])
    ws.append(["", *SCENARIOS])
    ws.append(["value per share (Rs)", "=DCF!B11", "=DCF!C11", "=DCF!D11"])
    ws.append(["versus last price", *[f"={c}3/$B$1-1" for c in "BCD"]])
    ws.column_dimensions["A"].width = 24


def build_company_model(
    con, symbol: str, a: Assumptions, as_of: date | None = None, out_dir: Path = PRIVATE
) -> Path:
    as_of = as_of or date.today()
    r = dcf_value(con, symbol, a, as_of)
    wb = Workbook()
    wb.active.title = "README"
    wb.active.append([DISCLAIMER])
    wb.active.append(
        [
            f"{symbol}: company model as of {as_of}, base year FY{r.inputs['base'].fy}. "
            "Private working file. Blue cells are the analyst's own assumptions."
        ]
    )
    _historicals(wb, con, symbol, as_of)
    _assumptions(wb, a, r.inputs)
    _dcf(wb, _projections(wb))
    _peers(wb, con, symbol, as_of)
    _scenarios(wb, con, symbol, as_of)
    p = out_dir / symbol / "model.xlsx"
    p.parent.mkdir(parents=True, exist_ok=True)
    wb.save(p)
    return p


def load_assumptions(
    con, symbol: str, as_of: date | None = None, out_dir: Path = PRIVATE
) -> Assumptions:
    """The analyst's assumptions.yaml. If absent, write a starting point from up to five years of
    history (medians; growth fading to 5%) for the analyst to edit. An existing file is never changed."""
    as_of = as_of or date.today()
    f = out_dir / symbol / "assumptions.yaml"
    if not f.exists():
        h = con.execute(
            "select fy, item, value_inr_cr v from fin_annual where symbol = ? and as_of <= ?",
            [symbol, as_of],
        ).df()
        if h.empty:
            raise LookupError(f"no annual results for {symbol} filed by {as_of}")
        h = h.pivot(index="fy", columns="item", values="v").tail(6)
        rev, g_end = h["revenue"], 0.05
        g0 = float((rev.iloc[-1] / rev.iloc[0]) ** (1 / max(len(rev) - 1, 1)) - 1)
        a = Assumptions(
            rev_growth=[round(g0 + (g_end - g0) * t / (YEARS - 1), 4) for t in range(YEARS)],
            ebitda_margin=[round(float((h["ebitda"] / rev).median()), 4)] * YEARS,
            tax_rate=0.25,
            capex_pct_rev=round(float((h["capex"] / rev).median()), 4),
            nwc_pct_rev=0.05,
            dep_pct_rev=round(float((h["depreciation"] / rev).median()), 4),
            terminal_g=g_end,
            kd=0.08,
            target_de=0.0,
        )
        f.parent.mkdir(parents=True, exist_ok=True)
        head = "# Starting point from history. Edit these: they are your assumptions.\n"
        f.write_text(head + yaml.safe_dump(a.model_dump(), sort_keys=False), encoding="utf-8")
    return Assumptions(**yaml.safe_load(f.read_text(encoding="utf-8")))
