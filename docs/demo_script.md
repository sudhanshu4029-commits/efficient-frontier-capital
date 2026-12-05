# Demo script: from a filing to a trade

Educational project. Personal paper portfolio. Not investment advice.

About ten minutes. It follows one filing through the fund: filing → event → view → challenge → Black–Litterman shift → risk check → factsheet. The app always reads a copy of the database, so the demo can't touch the fund. In showcase mode (`--showcase`, for any audience) stocks appear as codes, nothing is younger than three months, and the reasons and quotes behind views are hidden; steps 2 and 3 then show only the view's size, odds and dates, so talk them through from this script.

## 0. Set up (before the demo)

```
uv run efc app --showcase
```

Open the app on the Home page. Say the principle out loud: people and AI propose, the math sizes, risk can veto.

## 1. The filing and the event (1 minute)

Home page: "Filings labelled".

- A small model reads each exchange filing, drops the routine ones and labels the rest: type, materiality and a quote.
- Each event keeps a quote of at most 300 characters, checked word for word against the filing. No quote, no event. The filing itself is deleted after 30 days.

## 2. The view (2 minutes)

Page **Views and debate**: open one AI view.

- It says which stock does better (or which pair), by how much over how many months, with what confidence, and the chance the desk gives of being right.
- The source and quote are under it. Its time stamp is before the decision that uses it; the leakage audit checks this for every decision.

## 3. The challenge (1 minute)

Under the view: **Against it.**

- A second model argues the other side. A strong counter-case halves an AI view's confidence, a moderate one cuts it by a quarter.
- My own views are challenged too, but never cut automatically.

## 4. What the view does to expected returns (2 minutes)

Page **Theory lab**, section "What a view does".

- Pick a stock and a size. The bars show equilibrium returns before and after: the stock moves, and so do the stocks most correlated with it.
- The size of the move follows from the confidence (Idzorek). The model chose the confidence, not the weight.
- Scroll up: the frontier and capital allocation line, drawn from the same numbers.

## 5. The risk check (2 minutes)

Page **Risk room**, then **Committee archive**.

- The optimiser builds 20–30 names within the limits. Risk then checks the result again; a breach vetoes the trade, and nobody can override it.
- The archive shows every decision, any veto and any limit that had to be eased, with the reason.
- With Claude, through `efc mcp --showcase`: "Why does book E hold FIN-3?" The `why_held` tool answers with the index weight, the theory return, the return after views and the views behind it.

## 6. The record and the factsheet (2 minutes)

Page **Fund**, then the public track-record repository.

- Each book against the index, after costs, from the same starting money.
- Each decision's SHA-256 is published before the outcome is known, so the record can't be edited after the fact.
- Monthly: a factsheet per book after six months, the committee's Excel workbook (`uv run efc report pack <yyyymm>`) and a letter I approve before it leaves `drafts/`.

## Close (30 seconds)

The backtests show theory alone did not beat the index after costs, and nothing beat it by more than luck. The live record from 31 December 2026 is the real test of whether AI views or mine add anything. The scorecard will show it first.

---

Educational project. Personal paper portfolio. Not investment advice.
