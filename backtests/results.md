# Results note: does anything here beat the index?

Educational project. Personal paper portfolio. Not investment advice.

Written 3 December 2026, before any live decision. Numbers come from `ablation_table.csv`, `factor_check.csv` and `audit.md` in this folder.

## Short answer

Not so far. The theory-only book trailed the Nifty 100 in both periods. Adding a momentum view helped over 2012–2026 and hurt over 2023–2026. Its long-run lead over the index disappears once the index is given an estimate of the dividends it is missing. No lead over the index is statistically distinguishable from luck. The AI and human books have no backtest; they will be judged on the live record from 31 December 2026.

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
- Windows, parameters and the way trials are counted were written in `docs/decisions.md` before C was run on real data. B's results were already known then. They were committed together with the code, and the results in a later commit.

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
| Deflated Sharpe | 0.63 | 0.47 | 0.73 | 0.30 | 0.26 | 0.19 |

**The index is understated.** A is a price index without dividends, while B and C are built from dividend-adjusted prices. With an assumed yield of 1.2–1.5% a year, A would end near 6.4–6.6 over 2012–2026 and near 1.55–1.57 over 2023–2026, ahead of B in both windows and of C in the second, and level with or ahead of C over 2012–2026. This is an estimate, not the Nifty 100 total-return index, and it makes every alpha and information ratio above too generous.

**Survivorship matters for B.** With only today's index members B grew to 4.43; with the members of each date, including those later dropped, it grows to 4.14. The table uses the second.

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

The deflated Sharpe ratio is the probability that the true Sharpe ratio is above what the best of several worthless strategies would show by chance. Five variants were run (`docs/variants.csv`). The usual bar is 0.95. The best result here is 0.73, so none passes. The test is against cash, not the index, and the index itself scores 0.63, so most of C's 0.73 is the market's own return. Whether a book beats the index rests on its alpha and information ratio above, and neither is convincing.

## Leakage audit

PASS, with a limit on what that shows. The audit checks that every stored view was entered before the decision that used it, and no live decision exists yet. The 225 momentum views in the backtests are computed at the decision itself, so their time stamps prove nothing. Look-ahead there is covered by a test that corrupts all future data and checks that the past results of books B and C do not change.

## Why the AI books have no backtest

A language model may remember what happened to these companies in 2023–2026 even with names and dates hidden, so a good backtest would prove little. The AI books D and E are therefore not tested on the past. Book E, and book HE, which adds human views, run live from 31 December 2026.

## Live so far

Nothing yet. The first decisions are due on the evening of 31 December 2026. Views are then scored on hit rate and calibration as their horizons end.

## Limits of this evidence

- Ten former index members have no price history in the free source, so some survivorship bias remains.
- The first index change I have is from September 2012, so January to August 2012 uses the list as it stood just before it.
- Past market weights use today's share counts.
- The backtest trades at the month-end close; the live book trades at the next open, which is harder.
- 2026 risk-free rates repeat December 2025's.
- 47 months is too short to tell the books apart: every interval in the second window includes zero.
