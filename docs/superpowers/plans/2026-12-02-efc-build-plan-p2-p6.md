# Efficient Frontier Capital: Build Plan Part 2 (Phases P2 → P6)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native, chosen by Sudhanshu 2 Dec 2026) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On top of Part 1 (P0–P1.5), add the human-led research desk, the AI desks, full risk/compliance/CIO operations, the evidence (ablation + live scorecard), and the interfaces and LinkedIn-safe showcase.

**Architecture:** Same package `efc`. New subpackages `research/`, `views/`, `desks/`, `cio/`, `interfaces/`. All LLM use via `efc.llm.generate` / `generate_text` (Part 1, Task 3). All numbers in reports come from code; LLMs write prose only.

**Tech Stack:** Part 1 stack + Jinja2, WeasyPrint (in Docker), feedparser, python-telegram-bot (HTTP only), Streamlit, kaleido, `mcp` (FastMCP).

**Spec:** `docs/superpowers/specs/2026-12-02-efc-rebuild-design.md`. **Part 1:** `docs/superpowers/plans/2026-12-02-efc-build-plan.md` — its Global Constraints apply here unchanged, and its Interfaces (Tasks 1–18) are the names used below.

**Order:** P2 can start right after Part 1 Task 18. P3 needs Task 23 (View schema). P4 needs P3. P5 needs P4. P6 can start any time after P4. Task numbers continue from Part 1.

## Global Constraints (additions to Part 1)

- Coverage (default, editable in private `config/coverage.yaml`): IT services `TCS, INFY, HCLTECH, WIPRO`; FMCG `HINDUNILVR, ITC, NESTLEIND, BRITANNIA`.
- View caps and rules (fix in `docs/decisions.md` before first use): |q| ≤ 0.08 per 3 months, scaled linearly by `horizon_months/3`; confidence decay `c × 0.5^(age_days/30)`; devil's advocate cut for AI views: strong ×0.5, moderate ×0.75, weak ×1.0; human views never auto-cut.
- Momentum view: relative, long top decile / short bottom decile by 12–1 momentum, q = 0.02 over 3 months, confidence 0.30.
- Books: `A` benchmark, `B` no views, `C` quant, `D` ai, `E` ai+quant, `H` human, `HE` human+ai+quant. B's computation must stay identical to Part 1's `weekly_b`.
- Full source text may be cached only under `data/tmp/` (git-ignored) and is purged after 30 days; DuckDB stores fields and quotes ≤ 300 chars.
- Public outputs (README, showcase, LinkedIn) never contain current holdings, target prices or unmasked tickers for positions newer than 3 months.

## Review Focus

1. **LLM-drafted report text disagreeing with the model's numbers** → every number in a report comes from code via template variables; the LLM never writes digits into numeric fields. Test in Task 22.
2. **A view whose quote isn't in the source, or whose `as_of` is after the decision** → rejected with a logged reason, never reaches BL. Test in Task 30.
3. **Claude Pro limit or expired login mid-cycle** → cycle finishes without AI views, books D/E/HE hold or run with remaining sources, memo states it. Test in Task 34.
4. **Showcase export leaking a current holding or real ticker** → masked and delayed ≥ 3 months. Test in Task 42.
5. **Same announcement from NSE and BSE (or news + filing)** → one event, both sources kept. Test in Task 27.

---

## File Structure (new)

```
src/efc/
├── research/  fundamentals.py model_builder.py dcf.py thesis.py reports.py templates/*.md.j2
├── views/     schema.py store.py checks.py momentum.py to_bl.py scorecard.py
├── desks/     intake.py triage.py events.py masking.py analyst.py advocate.py ic_memo.py letter.py prompts/*.md
├── risk/      var.py stress.py monitor.py compliance.py   (limits.py from Part 1)
├── cio/       cycle.py steps.py notify.py
├── backtest/  ablation.py deflated.py label_history.py   (walkforward.py from Part 1)
└── interfaces/ app/ (Streamlit pages) showcase.py excel_pack.py mcp_server.py
config/ triage.yaml restricted.yaml stress.yaml coverage.example.yaml
tests/eval/ events.jsonl views.jsonl
```

---

## P2 Research desk

### Task 19: Fundamentals ingest

**Files:** Create `src/efc/research/fundamentals.py`, `config/line_items.yaml`; Test `tests/test_fundamentals.py`

**Interfaces:**
- Produces: `class FundamentalsSource(Protocol): def annual(self, symbol) -> pd.DataFrame; def quarterly(self, symbol) -> pd.DataFrame`; `CsvExportSource(root=data/raw/fundamentals/)` (vendor exports dropped per symbol; vendor chosen at this task and recorded in `docs/decisions.md` with the free fallback = exchange XBRL/annual reports); tables `fin_annual(symbol, fy, item, value_inr_cr, as_of)` and `fin_quarterly(symbol, quarter_end, item, value_inr_cr, as_of)` with canonical items from `line_items.yaml` (revenue, ebitda, pat, total_assets, total_liabilities, equity, cfo, capex, net_debt, shares_out, …); `as_of` = result filing date.

- [ ] **Step 1: Failing tests:** vendor column names map to canonical items; assets = liabilities + equity within 0.5% for fixture years; a quarter's `as_of` equals its filing date, not quarter end.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 20: DCF engine and Excel company model

**Files:** Create `src/efc/research/dcf.py`, `model_builder.py`; Test `tests/test_dcf.py`

**Interfaces:**
- Consumes: `fin_annual`, `scl` beta (Task 9), `rf`, ERP from `decisions`.
- Produces: `Assumptions(rev_growth: list[float], ebitda_margin: list[float], tax_rate, capex_pct_rev, nwc_pct_rev, terminal_g, kd, target_de)` (5 projection years); `wacc(beta, rf, erp, kd, tax, target_de) -> float`; `dcf_value(con, symbol, a: Assumptions) -> DCFResult(ev, equity_value, per_share, wacc, fcff: list[float])`; `build_company_model(con, symbol, a, scenarios={"bear","base","bull"}) -> Path` (`research/private/<symbol>/model.xlsx`, sheets Historicals, Assumptions with blue input cells, Projections, DCF, Peers (P/E, EV/EBITDA vs sector members), Scenarios — all as live formulas).

- [ ] **Step 1: Failing tests:** `wacc` on a toy set equals hand calc to 1e-6; `dcf_value` toy FCFF case equals hand calc to 1e-4; workbook DCF per-share (recalculated) within 0.5% of Python; Peers sheet contains only same-sector Nifty 100 members.
- [ ] **Step 2:** Implement. Run → PASS. Generate all 8 coverage models. Commit (code only; models are private).

### Task 21: Thesis and coverage store

**Files:** Create `src/efc/research/thesis.py`, `config/coverage.example.yaml`; Test `tests/test_thesis.py`

**Interfaces:**
- Produces: `Thesis(symbol, thesis, variant_view, catalysts: list[Catalyst(date, description)], kpis: list[KPI(name, item, direction: Literal["up","down"], threshold)], risks: list[str], kill_criteria: list[KillCriterion(item, op: Literal["<",">"], value, periods: int)], updated_at)`; stored as `research/private/<symbol>/thesis.yaml`; `check_theses(con, as_of) -> list[Alert(symbol, kind: Literal["kill","catalyst_due","kpi_miss"], detail)]` (catalysts due within 7 days).

- [ ] **Step 1: Failing tests:** a kill criterion `ebitda_margin < 0.20 for 2 quarters` fires only after two consecutive breaching quarters; catalyst 5 days out → `catalyst_due`.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 22: Report drafting (initiation, memo, preview, review)

**Files:** Create `src/efc/research/reports.py`, `templates/{initiation,memo,earnings_preview,earnings_review}.md.j2`, `desks/prompts/report_*.md`; Test `tests/test_reports.py`

**Interfaces:**
- Consumes: `dcf_value`, `Thesis`, `fin_*`, recent `events` (Task 27, optional), `generate_text(tier="writer")`.
- Produces: `draft_report(con, kind: Literal["initiation","memo","preview","review"], symbol, as_of) -> Path` (`research/private/<symbol>/<kind>_<date>.md` + `.pdf`). Templates hold all numbers as Jinja variables from code; the LLM fills only named prose blocks (`business`, `industry`, `thesis_narrative`, `risks_narrative`, `what_changed`) given facts and quotes. Memo template includes Thesis, Variant view, Catalysts, KPIs, Risks, Kill criteria, Proposed view (q, confidence, p_hit, horizon). Reports are drafts until `efc report signoff <path>` sets `signed_off_by`, `signed_off_at`.

- [ ] **Step 1: Failing tests (FakeProvider):** every numeric field in the rendered memo equals `dcf_value`/`fin_*` values; prose blocks containing digits that don't appear in the facts payload are rejected and re-requested once, then left as `[CHECK NUMBERS]`; disclaimer present; any quoted source ≤ 300 chars.
- [ ] **Step 2:** Implement. Run → PASS. Draft 1 initiation + 2 memos for Sudhanshu to edit and sign off. Commit.

### Task 23: View schema, store and human view entry

**Files:** Create `src/efc/views/schema.py`, `store.py`, `to_bl.py`; Modify `src/efc/cli.py`; Test `tests/test_views.py`

**Interfaces:**
- Produces: `Source(url: str, title: str, quote: str (≤300), published_at: datetime)`; `View(id: str, kind: Literal["absolute","relative"], long: list[str], short: list[str] = [], q: float, horizon_months: int = 3, confidence: float [0,1], p_hit: float [0,1], rationale: str, sources: list[Source] (≥1 unless source_type="quant"), as_of: datetime, source_type: Literal["human","ai","quant"], analyst: str, model_id: str | None, provider: str | None, prompt_version: str | None, status: Literal["active","superseded","rejected","expired"], supersedes: str | None)`; `save_view(con, v) -> str`; `active_views(con, as_of, source_types: set[str]) -> list[View]`; `to_viewspec(v) -> ViewSpec` (Part 1 Task 12); CLI `efc view add --file view.yaml` sets `as_of = now()` (rejects a YAML `as_of`), `source_type="human"`; views are immutable — edits create a new id with `supersedes`.

- [ ] **Step 1: Failing tests:** non-quant view with no sources fails validation; `p_hit` outside [0,1] fails; YAML with its own `as_of` is rejected; updating a view creates a new row and marks the old `superseded`; `to_viewspec` of a relative view gives long +1 / short −1 P-row.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 24: Thesis alerts wired to views

**Files:** Modify `src/efc/research/thesis.py`; Test `tests/test_thesis.py`

- [ ] **Step 1: Failing test:** when a `kill` alert fires for a symbol with an active human view, the view is flagged `needs_review=True` (not auto-changed) and an alert record is written.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

---

## P3 AI desks

### Task 25: Event intake

**Files:** Create `src/efc/desks/intake.py`; Test `tests/test_intake.py` (recorded fixtures)

**Interfaces:**
- Produces: `class IntakeSource(Protocol): def fetch(self, since: datetime) -> list[RawItem]`; `RawItem(source, url, title, symbol | None, published_at, fetched_at, text_path)`; sources `NSEAnnouncements`, `BSEAnnouncements`, `RssNews(feeds from config)`; table `events_raw`; full text to `data/tmp/` only; `purge_tmp(days=30)`. Respect site terms; polite rate limit; on block, log and use the other exchange.

- [ ] **Step 1: Failing tests:** fixture feed parsed to RawItems with symbol resolved via `symbol_map`; re-fetch is idempotent by URL; `purge_tmp` deletes files older than 30 days only.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 26: Rules triage

**Files:** Create `src/efc/desks/triage.py`, `config/triage.yaml`; Test `tests/test_triage.py`

**Interfaces:** `triage(item: RawItem) -> TriageResult(keep: bool, reason: str)`; drop rules: board-meeting intimation, trading-window closure, duplicate-copy filings, newspaper-publication notices, investor-meet schedules, loss-of-share-certificate notices.

- [ ] **Step 1: Failing tests:** each drop rule on a fixture title; a "Financial Results" item is kept. Both outcomes logged.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 27: Event labelling, quote check, dedupe, eval set

**Files:** Create `src/efc/desks/events.py`, `desks/prompts/label_event.md`, `tests/eval/events.jsonl` (40 hand-labelled), CLI `efc eval events --provider`; Test `tests/test_events.py`

**Interfaces:**
- Produces: `Event(id, symbol, type: Literal["results_surprise","guidance_change","orders_contracts","capital_action","m_and_a","rating_action","management_change","promoter_action","block_bulk_deal","regulatory_legal"], materiality: Literal["low","medium","high"], summary: str, quote: str (≤300), as_of: datetime, sources: list[str])`; `label_event(item) -> Event | None` (tier `triage`); `quote_found(quote, text) -> bool` (whitespace/case-normalised); `dedupe(events) -> list[Event]` (same symbol, type, within 2 days, quote similarity ≥ 0.8 → merge sources).

- [ ] **Step 1: Failing tests:** fabricated quote → event rejected; NSE + BSE copies of one result → one Event with two sources; FakeProvider JSON → valid Event.
- [ ] **Step 2:** Implement. Run → PASS. Run `efc eval events --provider ollama` and `--provider claude_sdk`; record accuracy for type and materiality in `docs/decisions.md` and pick the triage model. Commit.

### Task 28: Sector analysts and masking

**Files:** Create `src/efc/desks/analyst.py`, `masking.py`, `desks/prompts/analyst.md`; Test `tests/test_analyst.py`

**Interfaces:**
- Produces: `mask(text, mapping: dict[str,str]) -> str` / `unmask(text, mapping) -> str` (company names, tickers, dates → `CO_1`, `D_1`); `analyst_views(con, sector, as_of, mode: Literal["live","backtest"]) -> list[View]` from medium/high events in the last 30 days + latest `fin_quarterly`; tier `analyst`; prompt asks for facts and sourced reasoning, never price predictions; output `source_type="ai"`, `model_id`, `provider`, `prompt_version` filled.

- [ ] **Step 1: Failing tests:** masked prompt contains no coverage company names or 4-digit years (5 fixtures); unmask round-trips; `LLMUnavailable` → empty list + audit row, no exception.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 29: Devil's advocate

**Files:** Create `src/efc/desks/advocate.py`, `desks/prompts/advocate.md`; Test `tests/test_advocate.py`

**Interfaces:** `Challenge(view_id, counter_case: str, strength: Literal["weak","moderate","strong"], sources: list[Source])`; `challenge(view) -> Challenge` (tier `advocate`); `apply_challenge(view, ch) -> View` (AI: new superseding view with cut confidence per Global Constraints; human: unchanged, challenge stored).

- [ ] **Step 1: Failing tests:** strong challenge on AI view with c=0.6 → 0.3; on human view → 0.6 unchanged and challenge row stored.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 30: View checks

**Files:** Create `src/efc/views/checks.py`; Test `tests/test_view_checks.py`

**Interfaces:** `check_view(con, v, decision_ts) -> CheckResult(ok, reasons: list[str], adjusted: View)`: every source quote found in cached text (or stored quote for human views with URL), `as_of < decision_ts`, |q| cap scaled by horizon, decay applied, expired after horizon; `merge_duplicates(views) -> list[View]` (same kind/long/short/source_type → confidence-weighted q, max confidence).

- [ ] **Step 1: Failing tests:** `as_of` 1 minute after decision → rejected; q=0.12 at 3m → clipped to 0.08; 30-day-old view with c=0.6 → 0.3; quote missing from source → rejected.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 31: Momentum view and views-per-book

**Files:** Create `src/efc/views/momentum.py`; Modify `views/to_bl.py`; Test `tests/test_views_books.py`

**Interfaces:** `momentum_views(con, as_of) -> list[View]` (Global Constraints values, `source_type="quant"`); `views_for_book(con, book, as_of, decision_ts) -> list[ViewSpec]` (B none; C quant; D ai; E ai+quant; H human; HE all), each passed through `check_view` + `merge_duplicates`.

- [ ] **Step 1: Failing tests:** book mapping; B always empty; one end-to-end week on fixtures shows weights tilt only toward confident views.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

---

## P4 Risk, compliance, CIO, operations

### Task 32: VaR, stress, monitor

**Files:** Create `src/efc/risk/var.py`, `stress.py`, `monitor.py`, `config/stress.yaml`; Test `tests/test_risk_reports.py`

**Interfaces:** `hist_var(weights, monthly_rets, level=0.95) -> float`; `param_var(weights, cov, mu, level=0.95) -> float`; `stress(weights, con, scenario) -> float` (scenarios: GFC 2008-09-01→2009-02-27, Taper 2013-05-22→2013-08-28, COVID 2020-02-20→2020-03-23 replayed on current weights; sector shock −20% on largest sector); `monitor(con, book, as_of) -> RiskReport(var_h, var_p, drawdown, top5, sector_weights, factor_exposures, breaches)`; drawdown ≥ 15% from peak → `review_required`.

- [ ] **Step 1: Failing tests:** `param_var` on N(0.01, 0.05) single asset equals 0.01 − 1.645×0.05 magnitude within 1e-6; `hist_var` on a known 100-point series equals its 5th percentile; drawdown flag at 15%.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 33: Compliance desk

**Files:** Create `src/efc/risk/compliance.py`, `config/restricted.yaml`; Test `tests/test_compliance.py`

**Interfaces:** `compliance_check(con, cycle_date, book, target, views) -> LimitReport` — restricted symbols blocked; every non-quant view has ≥1 source with http(s) URL; every prior step of the cycle has an audit row. Veto = no trades.

- [ ] **Step 1: Failing tests:** restricted ticker in target → blocked; missing audit row → blocked.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 34: CIO cycle (state machine)

**Files:** Create `src/efc/cio/cycle.py`, `steps.py`; Modify `src/efc/live/jobs.py`; Test `tests/test_cycle.py`

**Interfaces:** `Step` enum `REFRESH, INTAKE, TRIAGE, LABEL, ANALYSE, CHALLENGE, CHECK, CONSTRUCT, RISK, COMPLIANCE, TRADE, SNAPSHOT, REPORT`; `run_cycle(con, cycle_date, books=("B","C","E","H","HE"), mode="live") -> CycleResult(per_book_status, ai_available: bool)`; each (cycle_date, step, book) runs once (idempotent, resumable); `LLMUnavailable` in LABEL/ANALYSE/CHALLENGE → `ai_available=False`, continue with remaining sources; stale data → stop before TRADE (Part 1 behaviour). `weekly_b` becomes a thin wrapper over `run_cycle(books=("B",))`.

- [ ] **Step 1: Failing tests:** B weights from `run_cycle` == Part 1 `weekly_b` on the same fixture date (exact); crash injected after CONSTRUCT then re-run → resumes at RISK, no duplicate trades; FakeProvider raising `LLMUnavailable` → cycle completes, D/E/HE use only remaining sources, `ai_available=False`.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 35: IC memo, alerts, schedules, budget

**Files:** Create `src/efc/desks/ic_memo.py`, `cio/notify.py`; Modify `src/efc/live/scheduler.py`; Test `tests/test_ops.py`

**Interfaces:** `ic_memo(con, cycle_date) -> Path` (`reports/ic/<date>.md`; facts table from code, prose from tier `writer`; states vetoes and `ai_available`); `notify(text) -> bool` (Telegram via `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`; no-op False if unset); schedule (Asia/Kolkata, NSE trading days): intake every 2h 09:00–18:00; refresh 18:30; committee Monday 09:00 (holiday → next trading day); monthly pack first trading day 19:00; token budget alert at 80% of `monthly_token_budget`; kill-criteria and veto alerts.

- [ ] **Step 1: Failing tests:** schedule on a fixture calendar with a Monday holiday moves committee to Tuesday; budget at 81% sends one alert (not repeated same day); memo contains every vetoed trade.
- [ ] **Step 2:** Implement. Run → PASS.
- [ ] **Step 3:** Unattended dry run: let one full cycle fire on schedule on the PC; read `audit_log` end to end; fix gaps. Commit.

---

## P5 Evidence

### Task 36: Close the membership gap
Only if Part 1 Task 6 shipped `current_only`. Same tests as Task 6; switch `membership_mode` to `point_in_time` and re-run A/B (as a new logged variant). Commit.

### Task 37: Masked historical labelling 2023–26

**Files:** Create `src/efc/backtest/label_history.py`; Test `tests/test_label_history.py`

**Interfaces:** `label_history(con, start=date(2023,1,1), end=date(2026,11,30), max_calls_per_day: int) -> Progress` — masked mode, resumable (progress table), stops at the daily cap or on `LLMUnavailable` and resumes next run; uses `triage` tier for labelling and `analyst` tier for views.

- [ ] **Step 1: Failing tests:** cap reached → stops cleanly and resumes from the next item; all prompts masked.
- [ ] **Step 2:** Implement; run daily until done (spread across days to stay inside Pro limits; log usage). Commit.

### Task 38: Ablation A–E, factor check, deflated Sharpe, leakage audit

**Files:** Create `src/efc/backtest/ablation.py`, `deflated.py`, `docs/variants.csv`; Test `tests/test_ablation.py`

**Interfaces:** `run_ablation(con) -> pd.DataFrame` (A, B from 2012; C, D, E from 2023-01; identical costs/constraints); `ablation_table(df) -> Path` (`backtests/ablation_table.csv`: Sharpe+90% CI, Sortino, Treynor, Jensen α+t, M², IR, TE, max DD, turnover, after costs); `factor_check(df, factors) -> Path` (D, E); `deflated_sharpe(sr, n_trials, skew, kurt, T) -> float` (Bailey & López de Prado); `leakage_audit(con) -> Path` (`backtests/audit.md`: every view `as_of` < decision; membership mode; variant count).

- [ ] **Step 1: Failing tests:** `deflated_sharpe` matches a published worked example within 1e-3; audit fails if any view `as_of` ≥ its decision time.
- [ ] **Step 2:** Freeze parameters in `docs/decisions.md`, add baseline row to `docs/variants.csv`, then run. Every later tweak gets a new variant row. Commit.

### Task 39: Live books H, HE and per-source scorecard

**Files:** Create `src/efc/views/scorecard.py`; Test `tests/test_scorecard.py`

**Interfaces:** `score_views(con, as_of) -> pd.DataFrame` per `source_type` and `analyst`: n, hit rate, Brier (on `p_hit`), calibration buckets [0–0.5, 0.5–0.6, 0.6–0.7, 0.7–0.8, 0.8–1.0], mean realised vs q; only views whose horizon has ended; hit = sign rule from spec §5.6. H and HE added to the live cycle's books from the first human view.

- [ ] **Step 1: Failing tests:** toy set of 4 resolved views gives hand-computed Brier and hit rate; unresolved views excluded.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 40: Results note
Write `backtests/results.md` from the template (question, method, table, factor check, deflated Sharpe, leakage audit, live-so-far, honest conclusion either way). Commit.

---

## P6 Interfaces and showcase

### Task 41: Streamlit app

**Files:** Create `src/efc/interfaces/app/Home.py` + `pages/{1_Fund,2_Research,3_Views_and_Debate,4_Risk_Room,5_IC_Archive,6_Scorecard,7_Theory_Lab}.py`; Test `tests/test_app_smoke.py` (Streamlit `AppTest`)

- [ ] **Step 1: Failing test:** every page renders on the fixture DB without exceptions and shows the disclaimer.
- [ ] **Step 2:** Implement (DuckDB read-only connection; Research page includes "add view" form calling `save_view`). Run → PASS. Commit.

### Task 42: Showcase mode

**Files:** Create `src/efc/interfaces/showcase.py`; Modify app pages; Test `tests/test_showcase.py`

**Interfaces:** `showcase_frame(df, ticker_cols, date_col, delay_months=3) -> pd.DataFrame` (drops rows newer than today − 3 months; replaces tickers with `<SECTOR>-<n>` stable aliases); `EFC_SHOWCASE=1` applies it on every page and adds the banner; `efc showcase export` writes PNGs (kaleido) to `exports/linkedin/`.

- [ ] **Step 1: Failing tests:** no exported row dated within 3 months; no real coverage ticker string in any exported text/PNG metadata; banner present.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 43: Excel IC pack
`excel_pack(con, month) -> Path` with frontier, CAL, SML, SCL and BL before/after charts (openpyxl). Test: workbook opens, has 5 chart sheets, disclaimer cell. Commit.

### Task 44: MCP server (ask the fund)
`interfaces/mcp_server.py` (FastMCP, read-only DuckDB): `why_held(ticker)`, `exposures()`, `last_rebalance()`, `view_history(ticker)`, `scorecard()`. Test each tool on the fixture DB. Register in Claude Desktop/Code config (documented in README). Commit.

### Task 45: Monthly investor letter with approval
`draft_letter(con, month) -> Path` (`drafts/letter_<yyyymm>.md`, numbers from code, prose tier `writer`); `efc letter approve <yyyymm>` moves it to `reports/letters/` and logs approver/time. Test: unapproved letter never appears in `reports/`. Commit.

### Task 46: README, write-up, demo, final sweep
README (principle, org chart, architecture and test-window diagrams from `docs/archive/2026-11-original-plan/diagrams/`, ablation table, live-record start date, limitations, how to run, disclaimer); `docs/writeup.md` ("Does AI add value to a theory-driven portfolio? Evidence from the Nifty 100", now also covering human views); `docs/demo_script.md` (filing → event → view → challenge → BL shift → CRO → factsheet); compliance sweep (no secrets in git history, no full articles stored, disclaimer everywhere). Commit.
