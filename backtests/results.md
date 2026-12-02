# Results note: does anything here beat the index?

Educational project. Personal paper portfolio. Not investment advice.

Written 3 December 2026, before any live decision. Numbers come from `ablation_table.csv`, `factor_check.csv` and `audit.md` in this folder.

## Short answer

Not so far. The theory-only book trailed the Nifty 100 in both periods. Adding a momentum view helped over 2012–2026 and hurt over 2023–2026. Its long-run lead over the index disappears once the index is given an estimate of the dividends it is missing. No result is statistically distinguishable from luck. The AI and human books have no backtest; they will be judged on the live record from 31 December 2026.

## Question

Starting from the index, does each added layer improve the result after costs?

| Book | What it adds |
|---|---|
| A | The Nifty 100 |
| B | Theory only: equilibrium returns, shrunk covariance, constrained optimiser |
| C | B plus one 12–1 month momentum view |
| D, E | D is B plus AI views, E is C plus AI views: not backtested (see below) |

## Method

- Decisions at each month-end use only data up to that day. The weights earn the next month's return.
- Same limits, same cost model and same index members for B and C. Members are those of each date, not today's.
- Windows, parameters and the way trials are counted were written in `docs/decisions.md` before C was run. B's results were already known then.

## Results after costs

| | A 2012–26 | B 2012–26 | C 2012–26 | A 2023–26 | B 2023–26 | C 2023–26 |
|---|---|---|---|---|---|---|
| Growth of 1 | 5.33 | 4.14 | 6.34 | 1.48 | 1.44 | 1.33 |
| Sharpe | 0.40 | 0.29 | 0.48 | 0.33 | 0.28 | 0.15 |
| Sharpe, 90% interval | 0.04 to 0.81 | −0.08 to 0.69 | 0.09 to 0.92 | −0.32 to 1.12 | −0.35 to 1.03 | −0.65 to 1.09 |
| Jensen's alpha a year (t) | | −1.5% (−1.2) | +1.7% (1.1) | | −0.7% (−0.5) | −2.6% (−0.9) |
| Information ratio | | −0.36 | 0.18 | | −0.25 | −0.45 |
| Maximum drawdown | −29% | −33% | −26% | −16% | −15% | −22% |
| Monthly turnover | | 4.8% | 22.1% | | 3.3% | 19.7% |
| Deflated Sharpe | | 0.47 | 0.73 | | 0.26 | 0.19 |

**The index is understated.** A is a price index without dividends, while B and C are built from dividend-adjusted prices. With an assumed yield of 1.2–1.5% a year, A would end near 6.4–6.6 over 2012–2026 and near 1.55–1.57 over 2023–2026, ahead of both books in both windows. This is an estimate, not the Nifty 100 total-return index, and it makes every alpha and information ratio above too generous.

**Costs matter for C.** Before costs it grew to 7.22; trading about a fifth of the book each month took that down to 6.34.

## Factor check

Four-factor regressions to December 2025, the last month of the IIMA factor file. Alphas are monthly, with HAC t-statistics.

| | Alpha (t) | Size | Momentum |
|---|---|---|---|
| B 2012–25 | −0.14% (−0.9) | −0.21 | −0.12 |
| C 2012–25 | −0.08% (−0.5) | −0.13 | +0.07 |
| B 2023–25 | +0.12% (0.6) | −0.27 | −0.14 |
| C 2023–25 | −0.04% (−0.2) | −0.20 | +0.04 |

No alpha differs from zero. C is a large-cap market portfolio with a small momentum tilt, which is what it was designed to be. The theory book leans against momentum.

## Was it luck?

The deflated Sharpe ratio is the probability that the true Sharpe ratio is above what the best of several worthless strategies would show by chance. Five variants were run (`docs/variants.csv`). The usual bar is 0.95. The best result here is 0.73, so none passes.

## Leakage audit

PASS. All 225 views used in the backtests were older than the decisions that used them. No live decision exists yet. A separate test corrupts all future data and checks that past results do not change.

## Why the AI books have no backtest

A language model may remember what happened to these companies in 2023–2026 even with names and dates hidden, so a good backtest would prove little. The AI books D and E are therefore not tested on the past. Book E, and book HE, which adds human views, run live from 31 December 2026.

## Live so far

Nothing yet. The first decisions are due on the evening of 31 December 2026. Views are then scored on hit rate and calibration as their horizons end.

## Limits of this evidence

- Ten former index members have no price history in the free source, so some survivorship bias remains.
- Past market weights use today's share counts.
- The backtest trades at the month-end close; the live book trades at the next open, which is harder.
- 2026 risk-free rates repeat December 2025's.
- 47 months is too short to tell the books apart: every interval in the second window includes zero.
