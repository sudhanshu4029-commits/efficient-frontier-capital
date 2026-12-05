# Efficient Frontier Capital

> Educational project. Personal paper portfolio. Not investment advice.

A paper-traded Nifty 100 fund run like a real investment firm. I (the analyst) and AI research desks propose sourced views; CAPM, Black–Litterman and a constrained optimiser size them; deterministic risk limits can veto any trade. The project measures, honestly and after costs, whether human views and AI views add value over theory alone.

**People and AI propose, the math sizes, risk can veto.**

- Language models never set a weight, override a limit or place a trade. They read filings, draft text and propose views in a fixed schema.
- No source, no view. Every view carries a quote found in its source and a time stamp before the decision that uses it.
- Every result is after costs. The live record is append-only, and each decision's hash is published before its outcome is known.

## Status

The theory-only book (B) goes live on paper at the **31 December 2026** close, together with momentum (C) and my own views (H). The AI books (E, HE) start the same evening. Each decision's SHA-256 goes to the public [track-record repository](https://github.com/sudhanshu4029-commits/efc-track-record); holdings stay private.

| Book | What drives it | Judged on |
|---|---|---|
| A | Nifty 100 index | — |
| B | Theory only: equilibrium returns, shrunk covariance, constrained optimiser | Backtest 2012–2026 and live |
| C | B plus a 12–1 month momentum view | Backtest 2012–2026 and live |
| E | C plus AI views from exchange filings | Live only |
| H | B plus my own views | Live only |
| HE | Everything: theory, momentum, AI and my views | Live only |

## Results so far
After costs, the theory-only book trailed the Nifty 100 in the backtests. Adding momentum helped over 2012–2026 and hurt over 2023–2026, and its long-run lead disappears once the index's missing dividends are estimated. No lead over the index is distinguishable from luck. The AI and human books have no backtest and are judged live. Full note: [`backtests/results.md`](backtests/results.md); the question and how it will be answered: [`docs/writeup.md`](docs/writeup.md).

| After costs | A 2012–26 | B 2012–26 | C 2012–26 | A 2023–26 | B 2023–26 | C 2023–26 |
|---|---|---|---|---|---|---|
| Growth of 1 | 5.33 | 4.14 | 6.34 | 1.48 | 1.44 | 1.33 |
| Sharpe | 0.40 | 0.29 | 0.48 | 0.33 | 0.28 | 0.15 |
| Maximum drawdown | −29% | −33% | −26% | −16% | −15% | −22% |
| Deflated Sharpe (bar: 0.95) | 0.63 | 0.47 | 0.73 | 0.30 | 0.26 | 0.19 |

The index column leaves out dividends (about 1.2–1.5% a year), so it is understated.

## How the firm is organised

![Org chart: a CIO orchestrator over research, quant and portfolio, risk and oversight desks](docs/img/org_chart.png)

Amber desks are language models; the rest is deterministic code. The CIO is plain Python that runs the weekly order of work: books that need no model decide first, so a slow or missing model can never delay book B.

## Architecture

```mermaid
flowchart LR
  subgraph Data
    P[Prices: Yahoo + NSE bhavcopy]
    I[Nifty 100 members, point in time]
    F[IIMA factors and risk-free rate]
    X[Exchange filings]
  end
  subgraph Desks["AI desks (Claude)"]
    T[Triage and event labels]
    V[Analyst views with quotes]
    D[Devil's advocate]
  end
  subgraph Engine["Deterministic engine"]
    Q[SCL, SML, Ledoit–Wolf, momentum]
    BL[Black–Litterman, Idzorek confidence]
    O[Constrained optimiser]
    R[Risk limits and compliance: veto]
    B[Paper broker with Indian costs]
  end
  DB[(DuckDB, one file)]
  subgraph Out["Interfaces"]
    S[Streamlit app and showcase]
    XL[Excel twin and committee pack]
    M[MCP server: ask the fund]
    L[Monthly letter, approved by a person]
    H[Public hash log]
  end
  P & I & F --> DB
  X --> T --> V --> D --> DB
  DB --> Q --> BL --> O --> R --> B --> DB
  DB --> S & XL & M & L
  B --> H
```

APScheduler runs two containers on Asia/Kolkata time with the NSE holiday calendar: `scheduler` (data, books B, C and H, factsheets) and `desks` (filings and books E and HE), so a Claude outage cannot stop book B.

## Test windows

```mermaid
gantt
  dateFormat YYYY-MM
  axisFormat %Y
  section Backtests
  Theory and momentum, 2012–2026 :2012-01, 2026-11
  Recent window, 2023–2026        :2023-01, 2026-11
  section Live paper record
  Every book, from 31 Dec 2026    :crit, 2026-12, 2027-12
```

The AI books have no backtest: a language model may remember how 2023–26 turned out, even with names hidden. The live record is the evidence.

## Quick start

```
uv sync
uv run efc db init
uv run efc data refresh
uv run pytest -q
uv run efc app
```

Python 3.12 via [uv](https://docs.astral.sh/uv/). The tests use synthetic data only, with no network or model calls. `.env.example` lists the optional settings.

## Folder map
| Path | What's there |
|---|---|
| `CLAUDE.md` | Rules and conventions for Claude Code working in this repo |
| `docs/superpowers/specs/2026-12-02-efc-rebuild-design.md` | The design: why, scope, phases, decisions |
| `docs/superpowers/plans/` | The build plans, task by task |
| `docs/decisions.md` | Every fixed parameter, dated, recorded before results |
| `docs/writeup.md`, `docs/demo_script.md` | The research question and a ten-minute walkthrough |
| `backtests/` | Backtest tables, factor check, leakage audit and the results note |
| `docs/archive/2026-11-original-plan/` | Original Nov 2026 blueprint, execution guide, tracker and diagrams (read-only reference) |
| `src/efc/` | The fund: data, quant, portfolio, views, AI desks, risk, execution, CIO, live clock, interfaces |
| `tests/` | Synthetic-data tests, no network or model calls |
| `config/`, `excel/` | Settings, limits and holidays; the Excel twin and its reconciliation |

## How the optimiser picks 20–30 names
Mean-variance utility with the v1 limits (10% stock, 25% sector, beta 0.85–1.15, tracking error ≤ 6%, turnover ≤ 30%/month, position ≤ 5% of 20-day traded value). Candidates are the top 40 by expected return plus the top 40 benchmark weights and current holdings. After a first solve, names under 2% are dropped (top 30 kept, topped up to 20), and the problem is solved again on that set. If the full limit set is infeasible, tracking error, then the beta band, then turnover are relaxed, each logged; if still infeasible, the previous weights are held.

## Running it
- `GIT_SHA=$(git rev-parse HEAD) docker compose build app`, then `docker compose --profile live up -d`. `scheduler` refreshes data each evening, decides books B, C and H once a week and fills at the next open. `desks` reads filings through the day and decides books E and HE; it signs in to the Claude plan with a token made by `claude setup-token` (see `.env.example`); there is no API key.
- `uv run efc app` opens the app on this PC: NAV, research and the form for my views, the debate, risk, committee archive, scorecard and a theory lab. It reads a copy of the database, so it can't hold up the fund.
- `uv run efc app --showcase` is the version to show others: stocks appear as codes, prices as indices, and nothing is younger than three months. Codes stop casual reading, but a return history could still be matched to a stock, which is why the three-month delay applies too. `uv run efc showcase export` writes charts for a post to `exports/linkedin/`.
- `uv run efc report pack 202612` writes the committee's Excel workbook for a month: frontier, capital allocation, security market and characteristic lines, and what the views did. It is also made on the first trading day of each month.
- `uv run efc mcp` lets Claude ask the fund questions, read-only: why a stock is held, risk exposures, the last rebalance, a stock's view history and the scorecard. Register it once with Claude Code:

  ```
  claude mcp add efc -- uv --directory C:\path\to\efficient-frontier-capital run efc mcp
  ```

  For Claude Desktop, add the same command under `mcpServers` in `claude_desktop_config.json`. For a demo, register `efc mcp --showcase` instead: it answers from the showcase copy, in codes and three months late.
- `uv run efc letter draft 202612` drafts the month's letter in `drafts/`, numbers from the record and one prose section from the writer desk. Edit it, then `uv run efc letter approve 202612` moves it to `reports/letters/` and records who approved it and when. The draft is also made on the first trading day of each month. The letter is private, like everything in `reports/`: it uses real names and is not for sharing as it stands.
- `uv run efc backtest ablation` re-runs the comparison in `backtests/` on a copy of the database (about two minutes).
- `uv run efc live rehearse` runs one full cycle for every book on a copy of the database.
- The containers and the `efc` commands share a lock file (`data/efc.duckdb.lock`), so they never write the database at the same time.
- `uv run efc live push-pending <track-record clone>` publishes new snapshot hashes. It reads files only, so the scheduler can stay up.

## Limitations

- **The benchmark leaves out dividends** (a price index stands in for the Nifty 100 total-return index), while the books include them. Comparisons flatter the books by roughly 1.2–1.5% a year, and the scorecard slightly favours positive views on single stocks.
- **Survivorship bias (mostly removed):** backtests use the Nifty 100 members of each date, rebuilt from NSE's index releases since 2012 (100 to 105 names at each month-end; the 15 changes with an empty company column were read by hand from scanned releases; 12 changes whose release I could not find are bridged at the next review). Ten former members that merged or were delisted (among them HDFC, Cairn, Mindtree, Reliance Capital and Jaiprakash Associates) have no price history in the free source, so a backtest can never hold them. Using past members took strategy B's 2012–2026 result from 4.43x to 4.14x after costs.
- **Market-cap weights** (for the equilibrium Π) use today's shares outstanding × historical prices, so past weights ignore buybacks, issues and free-float changes.
- **Backtest fills:** the monthly backtest assumes trades at the decision month-end close (weights earn the whole next month). The live book fills at the next open through the paper broker, so the backtest is mildly optimistic on timing.
- **Realised returns use the data as stored:** flagged months (|monthly| > 50% or a one-day jump > 35%) are kept out of estimation, but a backtest still earns them, since the price source is split- and bonus-adjusted and most flags are genuine moves. Any confirmed bad row must be corrected in `data/raw/`, not skipped.
- **The AI desks read only exchange filings**, not broker research, news or calls, so they see less than a professional analyst does.
- **A short live record says little about skill.** With a tracking error of 3–6% a year, 2% a year of extra return needs about 6 to 24 years to clear a one-sided 5% test. See [`docs/writeup.md`](docs/writeup.md).

---

Educational project. Personal paper portfolio. Not investment advice.
