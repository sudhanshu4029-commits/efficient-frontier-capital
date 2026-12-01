# Efficient Frontier Capital: Rebuild Design

**Date:** 2 Dec 2026 · **Owner:** Sudhanshu · **Status:** design for approval
**Supersedes (does not delete):** `Claude outputs/` Blueprint, Free Build Options brief, Execution Guide and Tracker (Nov 2026). Their theory core, formulas, limits, view schema and leakage rules still hold unless this doc changes them.

Educational project. Personal paper portfolio. Not investment advice.

---

## 1. Intent: why this exists

Sudhanshu wants an **equity research job**, buy-side first, sell-side as a strong second option. This project is the centrepiece of his resume and something he will genuinely use every week for himself.

The old blueprint was strong on portfolio theory and AI engineering but would impress a PM or quant interviewer more than an ER one: the AI formed the views and Sudhanshu's own judgement was invisible. The rebuild keeps everything that made the old design credible and adds what ER hiring managers look for:

- **His own company work:** models, valuation, written theses, earnings previews and reviews.
- **Sector depth:** two covered sectors, done properly.
- **A live, timestamped track record** of his calls versus the AI's calls versus pure theory, measured honestly after costs. Almost no candidate has this.

The principle stays: **people and AI propose, the math sizes, risk can veto.**

### What success looks like
- In an interview he can open the app and walk through: a stock he covers, his model, his thesis, how it became a sized position, how his calls have scored, and whether AI views added value.
- He has 2–3 initiation-style reports and a set of buy-side memos he can hand over as writing samples.
- The live record starts **31 Dec 2026** and keeps growing with no retroactive edits.
- A LinkedIn post can show the system without ever reading as a stock recommendation.

### Goals
1. Theory core (SCL, CAPM/SML, four-factor, Ledoit–Wolf, frontier, tangency, CAL/CML, y*, Black–Litterman with Idzorek, all performance measures), reconciled to an Excel twin. Unchanged from the blueprint.
2. **Research desk (new):** human-led coverage of ~8 companies in two sectors, AI as research assistant.
3. AI desks (event, sector analysts, devil's advocate) producing sourced, time-stamped views.
4. Risk desk with hard veto, paper broker with Indian costs, weekly committee run unattended on Sudhanshu's PC.
5. **Expanded evidence:** ablation now includes human views, plus a calibration scorecard per view source.
6. Interfaces: Streamlit app, Excel IC pack, ask-the-fund MCP server, monthly letter, **showcase mode** for LinkedIn.
7. **Switchable LLM layer:** Claude (plan via Agent SDK, or API key) or Ollama (local Docker), chosen per desk in config.

### Non-goals
- Real-money trading or broker order placement.
- Publishing stock recommendations, target prices or holdings to anyone.
- Intraday or high-frequency anything. Cadence is daily data, weekly committee, monthly reporting.
- Multi-asset (G-secs, gold) and risk parity: noted as "next" ideas, not in this build.
- n8n (explicitly excluded).

### Anti-goals (would make it a failure even if it works)
- The LLM sets weights or overrides a risk limit.
- A view without a verifiable source quote and timestamp reaches the optimiser.
- Any result shown before costs, or any backtest that silently used future data or today's index members.
- Retroactive edits to the live record.
- The project reads like a stock-tips service on LinkedIn.
- A sprawling codebase that is impressive to scroll but that Sudhanshu can't explain line by line in an interview.

---

## 2. Constraints

- **Runs on Sudhanshu's Windows PC**, in Docker, next to the Ollama container he already has. Cloud schedulers can't reach local Ollama, so scheduling is local.
- **Built by Claude Code**, fast, with tokens as the main budget. Sudhanshu reviews; he is not hand-writing most code. Design for small, testable tasks and a tight `CLAUDE.md`.
- **Paid tools are allowed** where they save real time or improve data quality (see §6). Every paid item must have a documented free fallback so the project still runs if a subscription lapses.
- **LLM switchable** between Claude and Ollama, per desk, by config only.
- **SEBI:** personal paper portfolio only; "not investment advice" on every page, export and post.
- **Copyright:** store extracted fields and short quotes, never full articles or transcripts.
- **Old files are never overwritten.** New docs live alongside them.
- **Hardware (checked 2 Dec 2026):** Windows 11 laptop, Intel Core Ultra 5 125H (14 cores), 15.5 GB RAM, Intel Arc integrated graphics only (no NVIDIA GPU), ~48 GB free on C:. Docker Desktop 29.9 on WSL2. Existing `ollama` container (CPU only, port 11434, volume `ollama`), currently stopped; installed models unknown. Python 3.14, uv 0.13.9, git, Claude Code 2.1 present. **Consequence:** local models are CPU-only and share RAM with the app, so Ollama is limited to small quantized models (~3–8B) and is used for triage and offline mode, not for the analyst or advocate desks by default. Pin the project to Python 3.12 via uv (scientific wheels, cvxpy).
- **Claude route: Sudhanshu's Claude Pro plan** (decided 2 Dec 2026), via Claude Code / the Agent SDK signed in with the plan. No API key by default; `claude_api` stays implemented but off. Pro limits are tight, so: rules + Ollama triage first, only material events reach Claude, response cache always on, historical labelling spread over many days, and the weekly committee must degrade gracefully (fall back to Ollama, or skip AI views that week and log it) if the plan limit is hit or the login has expired. Unattended runs need the plan login available inside the app container; if that proves unreliable, the scheduled job runs the Claude-tier steps on the host via the `claude` CLI and the builder documents it.
- **Greenfield.** As of 2 Dec 2026 no code, data pulls or Excel twin exist (tracker: 0 of 98 steps done). P1 writes everything from scratch.

---

## 3. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Local-first Python platform: one Python 3.12 package in Docker, DuckDB, built-in scheduler, Streamlit, a single LLM gateway with `claude` / `ollama` providers. | Fastest to build, cheapest in tokens, one language, runs where Ollama lives. Streamlit is less custom than a hand-built web app. |
| B | Full web stack: Postgres, FastAPI, Next.js, Prefect, all in Docker. | Looks most "production", but 2–3× the code, tokens and moving parts, none of which proves ER skill. |
| C | Agent-first: desks as Claude Agent SDK subagents, orchestration mostly prompts. | Least code, but hard to swap to Ollama, less repeatable, blurs "AI proposes, math decides". |

**Picked: A** (Sudhanshu, 2 Dec 2026). If a flashier public face is wanted later, a small static showcase site can read A's exported snapshots without touching the core.

---

## 4. What the system does (the weekly cycle)

The Nifty 100 is the universe; the fund holds ~20–30 names.

1. **Data refresh** (daily after close, IST, NSE holiday calendar): prices, benchmark TRI, factors, r_f, corporate actions, fundamentals (quarterly), announcements.
2. **Event intake and triage** (intraday + after close): announcements, results, transcripts, news → rules drop routine items → cheap model labels the rest (type, materiality, quote).
3. **Views**, from three sources, all in one schema:
   - **Human** (Sudhanshu, via the Research desk UI or a YAML/CLI entry): sourced, with confidence.
   - **AI** sector analysts, on material events.
   - **Quant** price momentum (12–1).
4. **Challenge:** devil's advocate writes the counter-case for every AI view and, on request, for human views (human confidence is never auto-cut; the counter-case is shown).
5. **Checks:** source exists and quote found, `as_of` < decision time, |Q| cap, duplicate merge, decay.
6. **Construct:** Π from market weights → Black–Litterman with Idzorek confidences → constrained optimiser.
7. **Risk:** hard limits (veto), VaR, stress, drawdown, exposures. Compliance: restricted list, public-data rule, audit completeness (veto).
8. **Trade:** whole-share paper orders at next available price with Indian costs.
9. **Report:** IC memo (weekly), factsheet + investor letter (monthly, Sudhanshu approves), scorecards.

Every step logs inputs and outputs to `audit_log`.

---

## 5. The parts

### 5.1 Theory core (unchanged from blueprint)
All formulas, constraints and checks in Blueprint pp. 2 and 4 and Execution Guide W1–W5 stand: SCL with HAC errors over 60 months, CAPM/SML alphas, four-factor loadings (IIMA), 12–1 momentum, sample and Ledoit–Wolf covariance, constrained frontier, tangency, CAL/CML, y* for A = 2, 4, 8, Π = λΣw_mkt, Black–Litterman hand-coded and matched to PyPortfolioOpt to 4 decimals, v1 constraints (10% stock, 25% sector, beta 0.85–1.15, TE ≤ 6%, turnover ≤ 30%/month, liquidity ≤ 5% of 20-day value, 20–30 names), performance measures with block-bootstrap intervals.

**Excel twin** stays: 15 stocks, reconciliation log with tolerances (0.001 betas/alphas, 0.5pp weights, 4dp BL posterior). Generated and checked by code where possible (openpyxl writes formulas; a recon script reads the calculated values via LibreOffice headless or Excel) so it costs few tokens to keep in sync.

### 5.2 Research desk (new, human-led)
The ER showcase. Sudhanshu is the analyst; AI is the associate.

- **Coverage:** IT services and FMCG, ~4 companies each, chosen from Nifty 100 members (proposed starting list in `config/coverage.yaml`: TCS, Infosys, HCLTech, Wipro; HUL, ITC, Nestlé India, Britannia; editable). Banking is phase-2 coverage after go-live (needs P/B, NIM, credit-cost style models rather than DCF).
- **Per covered company, the system produces drafts Sudhanshu edits and signs off:**
  - **Company model (Excel):** 10 years of historicals pulled from the fundamentals source, a 3-statement projection with clearly marked assumption cells, DCF (FCFF, WACC from CAPM beta and the project's r_f and ERP), relative valuation vs sector peers, and scenario (bear/base/bull). Generated by code, assumptions owned by him.
  - **Initiation report** (sell-side format): thesis, business, industry, financials, valuation, risks; Markdown → PDF. Target: 2–3 polished ones.
  - **Investment memo** (buy-side format, 1–2 pages): thesis, variant view vs consensus, catalysts with dates, key KPIs, risks, **kill criteria** ("what would make me wrong"), suggested view (Q, confidence, horizon).
  - **Earnings preview** before results (what to watch, his estimates vs last quarter) and **earnings review** after (beat/miss, what changed, view updated or not). AI drafts both from filings and the call transcript.
  - **Thesis tracker:** KPIs and catalysts per company, flagged when a filing or event touches them; kill criteria hit → alert.
- **Human views** enter the same View schema with `source_type = 'human'`, timestamp locked at submission, and go to Black–Litterman like any other view.
- **Write-ups never include a public target price**; the "target" lives in the private model and the view's Q.

### 5.3 AI desks
As in the blueprint (event desk, sector analysts, devil's advocate, IC memo writer, IR letter drafter, factsheet narrative), with:
- Ten-type event taxonomy and the View schema from Blueprint p. 4, plus `source_type` (`human` / `ai` / `quant`), `model_id`, `provider`, `prompt_version`.
- Fact extraction, not price prediction. Masked mode (`mode='backtest'`) hides names and dates for historical runs.
- Small hand-labelled eval sets (events, views) used as regression tests when prompts or providers change, so switching Claude ↔ Ollama is measured, not guessed.

### 5.4 LLM gateway (the switch)
One module, `efc.llm`, is the only code that talks to a model.

- **Interface:** `generate(task, messages, schema=PydanticModel) -> validated object`, plus `generate_text` for memos. Retries on schema failure (bounded), then fails loudly.
- **Tasks map to tiers** in `config/llm.yaml`: `triage`, `analyst`, `advocate`, `writer`. Each tier names a provider and model, default: triage → `ollama:<small ~3–8B model chosen by eval>`; analyst, advocate, writer → `claude_sdk` (Pro plan). Changing one line switches a desk.
- **Providers:**
  - `claude_sdk`: Claude Agent SDK signed in with his Claude plan (no API key).
  - `claude_api`: Anthropic API with key, with prompt caching and batch for historical labelling.
  - `ollama`: HTTP to the existing Ollama container (`/api/chat` with JSON-schema `format`).
- **Response cache** keyed by (provider, model, prompt hash, schema version) in DuckDB, so re-runs and backtests don't re-spend tokens.
- **Usage log** (date, desk, provider, model, tokens, cost, latency) replaces the old spreadsheet log.
- **Global override:** `EFC_LLM_PROVIDER=ollama` forces all tiers local (offline / zero-cost mode).

### 5.5 Risk, execution, orchestration
- Risk and compliance as in Blueprint p. 4 and Guide W8–W9. Stale data = hard stop, never trade.
- Paper broker with verified Indian cost rates (date-checked), next-available-price fills, notional NAV (default ₹1 crore, a config value).
- **CIO** = plain Python state machine, idempotent per (cycle_date, step), resumable after failure.
- **Scheduler (replaces n8n):** APScheduler inside the long-running app container, IST, NSE holiday calendar. Jobs: daily refresh, event intake, Monday committee, monthly report. If the PC was off at a scheduled time, the job runs on next start ("catch-up" with stale-data guard).
- **Alerts:** Telegram bot (free) for failures, vetoes, kill-criteria hits and "memo ready for approval".

### 5.6 Evidence
- **Backtests:** A benchmark (Nifty 100 TRI), B theory only from 2012, C + momentum, D + AI views, E + AI + momentum, from 2023, all after costs, point-in-time membership, masked AI.
- **Live (from 31 Dec 2026):** B, C, E and **H (human views) and H+E (everything)** run side by side as parallel paper books. Human views can't be backtested, so they are judged live only.
- **B's live definition is fixed on 31 Dec:** optimiser constraints, cost model and hard-limit veto are all in from the first snapshot. P4 adds VaR, stress, CIO and alerts, which report on B but do not change how its weights are computed. Any later change to B's method is a new, separately named book, never an edit to B.
- **Scorecard rules (fixed before 31 Dec, my call):** every view records `horizon_months` and an explicit `p_hit` (probability the view is right) at entry, separate from the Idzorek confidence. A *hit* = realised return over the horizon has the same sign as Q (absolute views: excess over CAPM expected; relative views: long minus short). Brier score uses `p_hit`.
- **Per-source scorecard:** hit rate, Brier score / calibration curve by confidence bucket, average realised vs predicted Q, for `human`, each AI desk, and `quant`. This is the "how good are my calls" slide.
- Four-factor regression on D, E, H; deflated Sharpe using the variant count; bootstrap intervals everywhere.
- **Tamper-evident live record:** each week the full book snapshot is hashed (SHA-256) and the hash alone is committed to a small public GitHub repo; the snapshot itself stays private. Later he can reveal snapshots to prove nothing was backfilled, without having published holdings in real time.

### 5.7 Interfaces
- **Streamlit app** (local; pages): Fund (NAV vs TRI for all books, measures), Research (coverage list, models, memos, reports, thesis tracker, add a view), Views & Debate (all views with sources and counter-cases), Risk Room, IC Archive (memos, approvals, vetoes), Scorecard, Theory Lab (SCL, SML, frontier, CAL, BL before/after charts).
- **Showcase mode:** a toggle that masks tickers (e.g. "IT-1") and delays all holdings data by ≥ 3 months, adds the disclaimer banner, and exports screenshots/GIF-friendly views for LinkedIn. Never shows a current position or target.
- **Excel IC pack** monthly (frontier, CAL, SML, SCL, BL charts).
- **MCP server** (read-only over DuckDB): `why_held`, `exposures`, `last_rebalance`, `view_history`, `scorecard`, usable from Claude Desktop / Claude Code.

---

## 6. Tools and data

| Need | Primary | Free fallback |
|---|---|---|
| Language/env | Python 3.12, uv, Docker Desktop (WSL2) | same |
| Stats/opt | pandas, numpy, statsmodels, scipy, cvxpy, PyPortfolioOpt | same |
| Storage | DuckDB (single file, mounted volume) | same |
| Prices, corporate actions | A paid EOD source with NSE coverage and adjusted prices (builder to evaluate e.g. EODHD; must be verified for split/bonus accuracy) | yfinance `.NS` |
| Fundamentals (10-yr P&L, BS, CF, quarterly) | Paid export from an Indian fundamentals provider (builder to evaluate Screener.in premium export, Trendlyne, Tijori, or similar; pick on data quality + export ease) | Annual reports / exchange XBRL filings |
| Index membership, TRI | niftyindices.com, NSE index review circulars | same |
| Factors, r_f | IIMA factor library; RBI 91-day T-bill | same |
| Announcements, results, transcripts | NSE/BSE corporate filings (transcripts are filed with exchanges) | company IR pages |
| News | RSS feeds (headline + link + short quote only) | same |
| LLM | Claude (plan via Agent SDK, or API) | Ollama local |
| App | Streamlit + Plotly | same |
| Reports | Markdown → PDF (e.g. WeasyPrint or Typst) | Markdown only |
| Scheduling | APScheduler in container | Windows Task Scheduler calling `docker compose run` |
| Alerts | Telegram bot | log file |
| CI | GitHub Actions (lint, tests, recon on synthetic data; no LLM calls in CI) | local `pytest` |

Paid-source choices and prices are verified by the builder at the step that needs them and recorded in `docs/decisions.md` with the date.

---

## 7. Phases (Claude Code pace)

Each phase is a set of small tasks with a test or a reconciliation as the "done" check. Rough sizing assumes Claude Code builds and Sudhanshu reviews daily.

| Phase | Builds | Done when | Target |
|---|---|---|---|
| **P0 Foundation** | Repo, uv, Docker Compose (app + link to existing Ollama), config system, DuckDB schema, LLM gateway with all three providers + cache + usage log, CI, README stub with disclaimer, `CLAUDE.md` | `efc llm smoke --provider ollama` and `--provider claude_sdk` both return a validated object; CI green | ~2–3 days |
| **P1 Data + theory core** | Universe, point-in-time membership (timeboxed, fallback logged), prices, TRI, factors, r_f, SCL/CAPM/factors/momentum, covariance, frontier, tangency, CAL, market weights, Π, BL, constraints, A/B walk-forward, performance + bootstrap, Excel twin + recon | Recon all PASS; B results with intervals | by ~20 Dec |
| **P1.5 Live clock** | Freeze B params; minimal paper broker with the verified Indian cost model and the hard-limit check (pulled forward from P4 so B is live *after costs and within limits* from day one); weekly scheduler for B; hash-commit repo; scorecard rules fixed in `docs/decisions.md` | **First B snapshot hash committed at 31 Dec 2026 close** (protected date) | 31 Dec |
| **P2 Research desk** | Fundamentals ingest, Excel model generator, memo/initiation/preview/review templates + AI drafting, thesis tracker, human view entry | 8 models generated; 1 initiation + 2 memos drafted and signed off | early Jan |
| **P3 AI desks** | Intake, triage, event labelling, analysts, advocate, checks, masking, eval sets | A week of sourced AI views; eval accuracy recorded for Claude and Ollama | mid Jan |
| **P4 Risk, execution, CIO** | Limits/veto, VaR, stress, costs, paper broker, CIO, compliance, scheduler jobs, alerts, failure handling | One full weekly cycle runs unattended with a clean audit log | late Jan |
| **P5 Evidence** | Historical masked labelling, ablation A–E, factor check, deflated Sharpe, leakage audit, scorecards, live books H and H+E | Results note written, honest either way | early Feb |
| **P6 Interfaces + showcase** | Streamlit pages, showcase mode, Excel IC pack, MCP server, letters, README, write-up, demo script | Demo you could screen-share; LinkedIn-safe export | mid Feb |

**Never cut:** Excel reconciliation, point-in-time data and timestamps, costs in every result, the ablation with factor check, leakage controls, the live record, the paper-only rule and disclaimer.
**Safe to postpone:** MCP server, Theory Lab page, parametric VaR, banking coverage, demo polish.

---

## 8. Token discipline (build time and run time)

Build time (Claude Code):
- `CLAUDE.md` is short and points to this doc; it states conventions once so they aren't re-explained.
- Work in small tasks, one module + its test per task; tests first for math.
- Never read raw data files or DuckDB dumps into context; use summary queries (`head`, counts, schema).
- Synthetic fixtures for tests; no network or LLM calls in tests.

Run time:
- Rules triage before any model; Ollama for triage by default; strongest model only for the advocate and memos.
- Response cache, prompt caching and batch on the API route; historical labelling spread over days on the plan route.
- Usage log reviewed weekly; a monthly token budget in config with an alert at 80%.

---

## 9. Decided vs left to the builder

**Decided with Sudhanshu**
- Purpose: resume centrepiece for ER roles (buy-side first, sell-side open) + genuine personal use.
- LinkedIn: glimpses of what was built, never recommendations.
- Approach A.
- Claude Code builds; move fast; save tokens.
- Paid tools OK; LLM switchable Claude ↔ Ollama; no n8n.
- Claude via his Claude Pro plan wherever Claude is used.

**My calls (open to his correction)**
- Code repo public on GitHub (resume link); data, DuckDB, holdings, company models, `coverage.yaml` targets and any paid-vendor data stay private and git-ignored; CI uses synthetic data only. If he prefers private, nothing else changes.
- Coverage sectors IT services + FMCG (~4 each); banking later.
- Research desk is human-led with AI drafting; human views go into BL as their own source.
- Live books H and H+E added to the ablation; per-source calibration scorecard.
- Hash-commit live record instead of publishing weights.
- Showcase mode with masking and ≥ 3-month delay.
- APScheduler + Telegram alerts; notional NAV ₹1 crore.
- 31 Dec 2026 live clock for B is protected; everything else flexes.

**Left to the builder**
- Exact paid data vendors (within §6 criteria), PDF engine, Ollama model choices per tier after eval, schema details, file layout within `src/efc/`, Streamlit layout, backtest rebalance frequency (fix before testing and log it).
- All "Decisions to fix before you test" from the Execution Guide p. 16, recorded in `docs/decisions.md` before results are seen.
