# Does AI add value to a theory-driven portfolio? Evidence from the Nifty 100

Educational project. Personal paper portfolio. Not investment advice.

Sudhanshu Singh · written 5 December 2026, before the first live decision

## The question

Large language models can now read an exchange filing, pull out what matters and argue about it. Fund managers are starting to put them in the research process. Two questions follow, and the same two apply to a human analyst:

1. Do the views they propose improve a portfolio that is already built well from theory, after costs?
2. Can that be measured honestly, given how easily backtests flatter a strategy?

Efficient Frontier Capital is a paper-traded fund built to answer both for the Nifty 100. It runs several books side by side that differ in one layer at a time, so each layer's contribution can be read off as a difference between two books.

## Design

### One layer at a time

| Book | Adds | Comparison that isolates it |
|---|---|---|
| A | The Nifty 100 index | — |
| B | Theory: CAPM equilibrium returns, Ledoit–Wolf covariance, a constrained optimiser | B − A: does theory beat the index? |
| C | A 12–1 month momentum view | C − B: does a known factor help? |
| E | AI views from exchange filings | E − C: do AI views add anything to theory and momentum? |
| H | My own views | H − B: do my views add anything to theory? |
| HE | Everything together | HE − C: AI and human views together |

Every book uses the same limits (10% a stock, 25% a sector, beta 0.85–1.15, tracking error at most 6%, turnover at most 30% a month), the same cost model and the same paper broker. Views enter only through Black–Litterman, so a view moves expected returns by an amount set by its stated confidence, and the optimiser then decides what that is worth within the limits.

### What the models may and may not do

The AI desks are Claude models. A small one sorts and labels filings; a larger one proposes views; a third argues against each view, and a strong counter-case cuts the view's confidence. None of them sets a weight, changes a limit or places a trade. A view must fit a fixed schema, quote its source (the quote is checked against the filing), carry a time stamp before the decision that uses it, and stay within a size cap. Everything after that is deterministic and tested against an Excel twin of the same calculations.

The same rules bind my own views: a source, a quote, a horizon, a confidence that sets the size and, separately, the chance I give of being right, which is scored later.

### Guarding against flattering results

- **Look-ahead.** Every row has a time stamp, membership is point in time, and fills are at the next open. A test corrupts all future data and checks that past results do not change.
- **Survivorship.** Index members of each date were rebuilt from NSE releases since 2012. Ten former members with no free price history remain a known gap.
- **Multiple testing.** Every variant run is listed in `docs/variants.csv`, and the deflated Sharpe ratio counts them.
- **Costs.** Indian taxes, charges and slippage are in every number, about 0.34% for a round trip.
- **Memory of the future.** A language model may remember how 2023–26 turned out, even with company names and dates hidden. So the AI books have no backtest at all. They are judged only on decisions made after the model's training, in real time.
- **A record that cannot be rewritten.** Each live decision is snapshotted and its SHA-256 published in a public repository before its outcome is known. A change of method means a new book name, never an edit.

## Evidence so far: theory and momentum

Backtests from January 2012 and January 2023 to November 2026, monthly decisions, after costs:

| | A 2012–26 | B 2012–26 | C 2012–26 | A 2023–26 | B 2023–26 | C 2023–26 |
|---|---|---|---|---|---|---|
| Growth of 1 | 5.33 | 4.14 | 6.34 | 1.48 | 1.44 | 1.33 |
| Sharpe | 0.40 | 0.29 | 0.48 | 0.33 | 0.28 | 0.15 |
| Jensen's alpha a year (t) | | −1.5% (−1.2) | +1.7% (1.1) | | −0.7% (−0.5) | −2.6% (−0.9) |
| Deflated Sharpe | 0.63 | 0.47 | 0.73 | 0.30 | 0.26 | 0.19 |

Theory alone trailed the index in both windows. Momentum helped over the long window and hurt over the recent one. The index here is a price index without dividends; with an estimated 1.2–1.5% yield it would end near 6.4–6.6 over 2012–2026, level with or ahead of C. Four-factor regressions find no alpha in either book. The best deflated Sharpe ratio, 0.73, is short of the usual 0.95 bar, and the index alone scores 0.63. **No lead over the index is distinguishable from luck.** Details: [`backtests/results.md`](../backtests/results.md).

This is the expected answer for a large-cap, long-only, limit-bound portfolio, and it sets the bar the views have to clear.

## How the live record will be judged

These rules are fixed in `docs/decisions.md` (row `live_evaluation`) before the first live decision.

- **Books.** Monthly active return after costs for E − C, H − B and HE − C. Reported quarterly from March 2027 with its tracking error, information ratio and a 90% stationary-bootstrap interval for the mean.
- **Views.** Per source, once at least 30 views have been scored: hit rate, Brier score against the coin-toss value of 0.25, and calibration by stated chance. The momentum rule is scored the same way, as a benchmark for the opinions.
- **What would count as evidence that a layer adds value:** a 90% interval for its active return that lies above zero, together with a Brier score below 0.25 on at least 30 scored views. Anything less is reported as "no evidence yet", not as a small win.

**Expect a long wait.** With a tracking error of 3–6% a year, an honest 2% a year of extra return needs about (1.645 × 3 / 2)² ≈ 6 to (1.645 × 6 / 2)² ≈ 24 years to clear a one-sided 5% test. One year of live data can show that the process works and that views are calibrated or not. It cannot show skill. The scorecard on views will speak sooner than returns, because there are many views and each is scored on its own.

## Limitations

- The benchmark is a price index until a Nifty 100 total-return file is loaded, which flatters every book against it.
- Past market weights use today's share counts, not historical free float.
- The backtest trades at the month-end close; the live books trade at the next open.
- The AI desks read only exchange filings, not broker research, news or calls, so they see less than a professional analyst does.
- It is one fund, one market and, live, one period. A good or bad year will say more about that year than about AI.

---

Educational project. Personal paper portfolio. Not investment advice.
