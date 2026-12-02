# Leakage audit

Educational project. Personal paper portfolio. Not investment advice.

**Result: PASS**

- Views used by live decisions: 0. Views not older than the decision that used them: 0.
- Backtest decisions used 225 momentum views. These are computed at the decision, so their time stamp proves nothing. The test in the last line covers them.
- Index membership: `point_in_time`.
- Variants run so far (docs/variants.csv): 5.
- Look-ahead in prices: `test_poison_future_no_lookahead` corrupts all future data and checks that the past results of books B and C do not change.
