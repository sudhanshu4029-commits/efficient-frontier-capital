# Efficient Frontier Capital

> Educational project. Personal paper portfolio. Not investment advice.

A paper-traded Nifty 100 fund run like a real investment firm. I (the analyst) and AI research desks propose sourced views; CAPM, Black–Litterman and a constrained optimiser size them; deterministic risk limits can veto any trade. The project measures, honestly and after costs, whether human views and AI views add value over theory alone.

**People and AI propose, the math sizes, risk can veto.**

## Status
Data layer, theory core, paper broker and live clock are built. Theory-only fund (strategy B) goes live on paper at the 31 Dec 2026 close.

## Results so far
After costs, the theory-only book trailed the Nifty 100 in the backtests. Adding momentum helped over 2012–2026 and hurt over 2023–2026, and its long-run lead disappears once the index's missing dividends are estimated. No lead over the index is distinguishable from luck. The AI and human books have no backtest and are judged live. Full note: [`backtests/results.md`](backtests/results.md).

## Folder map
| Path | What's there |
|---|---|
| `CLAUDE.md` | Rules and conventions for Claude Code working in this repo |
| `docs/superpowers/specs/2026-12-02-efc-rebuild-design.md` | The design: why, scope, phases, decisions |
| `docs/superpowers/plans/2026-12-02-efc-build-plan.md` | Step-by-step build plan (P0–P1.5 in detail, P2–P6 roadmap) |
| `docs/archive/2026-11-original-plan/` | Original Nov 2026 blueprint, execution guide, tracker and diagrams (read-only reference) |
| `src/efc/`, `tests/`, `config/`, `excel/` | Created during the build |

## How the optimiser picks 20–30 names
Mean-variance utility with the v1 limits (10% stock, 25% sector, beta 0.85–1.15, tracking error ≤ 6%, turnover ≤ 30%/month, position ≤ 5% of 20-day traded value). Candidates are the top 40 by expected return plus the top 40 benchmark weights and current holdings. After a first solve, names under 2% are dropped (top 30 kept, topped up to 20), and the problem is solved again on that set. If the full limit set is infeasible, tracking error, then the beta band, then turnover are relaxed, each logged; if still infeasible, the previous weights are held.

## Running the live clock
- `GIT_SHA=$(git rev-parse HEAD) docker compose build app`, then `docker compose --profile live up -d`. `scheduler` refreshes data each evening, decides books B, C and H once a week and fills at the next open. `desks` reads filings through the day and decides books E and HE; it signs in to the Claude plan with a token made by `claude setup-token` (see `.env.example`); there is no API key.
- `uv run efc app` opens the app on this PC: NAV, research and the form for my views, the debate, risk, committee archive, scorecard and a theory lab. It reads a copy of the database, so it can't hold up the fund.
- `uv run efc app --showcase` is the version to show others: stocks appear as codes and nothing is younger than three months. `uv run efc showcase export` writes charts for a post to `exports/linkedin/`.
- `uv run efc report pack 202612` writes the committee's Excel workbook for a month: frontier, capital allocation, security market and characteristic lines, and what the views did. It is also made on the first trading day of each month.
- `uv run efc mcp` lets Claude ask the fund questions, read-only: why a stock is held, risk exposures, the last rebalance, a stock's view history and the scorecard. Register it once with Claude Code:

  ```
  claude mcp add efc -- uv --directory C:\path\to\efficient-frontier-capital run efc mcp
  ```

  For Claude Desktop, add the same command under `mcpServers` in `claude_desktop_config.json`. With `EFC_SHOWCASE=1` in its environment it answers from the showcase copy.
- `uv run efc letter draft 202612` drafts the month's letter in `drafts/`, numbers from the record and one prose section from the writer desk. Edit it, then `uv run efc letter approve 202612` moves it to `reports/letters/` and records who approved it and when. The draft is also made on the first trading day of each month.
- `uv run efc backtest ablation` re-runs the comparison in `backtests/` on a copy of the database (about two minutes).
- `uv run efc live rehearse` runs one full cycle for every book on a copy of the database.
- The containers and the `efc` commands share a lock file (`data/efc.duckdb.lock`), so they never write the database at the same time.
- `uv run efc live push-pending <track-record clone>` publishes new snapshot hashes. It reads files only, so the scheduler can stay up.

## Limitations
_Filled in as the build goes._

- **The benchmark leaves out dividends** (a price index stands in for the Nifty 100 total-return index), while the books include them. Comparisons flatter the books by roughly 1.2–1.5% a year, and the scorecard slightly favours positive views on single stocks.
- **Survivorship bias (mostly removed):** backtests use the Nifty 100 members of each date, rebuilt from NSE's index releases since 2012 (100 to 105 names at each month-end; the 15 changes with an empty company column were read by hand from scanned releases; 12 changes whose release I could not find are bridged at the next review). Ten former members that merged or were delisted (among them HDFC, Cairn, Mindtree, Reliance Capital and Jaiprakash Associates) have no price history in the free source, so a backtest can never hold them. Using past members took strategy B's 2012–2026 result from 4.43x to 4.14x after costs.
- **Market-cap weights** (for the equilibrium Π) use today's shares outstanding × historical prices, so past weights ignore buybacks, issues and free-float changes.
- **Backtest fills:** the monthly backtest assumes trades at the decision month-end close (weights earn the whole next month). The live book fills at the next open through the paper broker, so the backtest is mildly optimistic on timing.
- **Realised returns use the data as stored:** flagged months (|monthly| > 50% or a one-day jump > 35%) are kept out of estimation, but a backtest still earns them, since the price source is split- and bonus-adjusted and most flags are genuine moves. Any confirmed bad row must be corrected in `data/raw/`, not skipped.
