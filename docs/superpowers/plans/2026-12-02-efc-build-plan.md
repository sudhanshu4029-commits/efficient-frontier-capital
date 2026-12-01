# Efficient Frontier Capital: Build Plan (Phases P0 → P1.5, plus roadmap)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native, chosen by Sudhanshu 2 Dec 2026) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the foundation, data layer and theory core of Efficient Frontier Capital, and put the theory-only fund (strategy B) live on paper, after costs and within limits, with its first tamper-evident snapshot at the **31 Dec 2026** close.

**Architecture:** One Python 3.12 package (`efc`) running in Docker on Sudhanshu's Windows PC beside the existing CPU-only `ollama` container. DuckDB is the single store. Every model call goes through one LLM gateway (`efc.llm`) with `claude_sdk` (Claude Pro plan), `claude_api` (off by default) and `ollama` providers chosen per tier in config. Deterministic code owns all math, limits and trades.

**Tech Stack:** Python 3.12 (uv), pandas, numpy, statsmodels, scipy, cvxpy, PyPortfolioOpt, DuckDB, Pydantic v2, pydantic-settings, typer, httpx, claude-agent-sdk, yfinance, openpyxl, plotly, APScheduler, pytest, ruff, Docker Compose, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-02-efc-rebuild-design.md` (read it first). Theory formulas, limits and leakage rules it inherits live in `docs/archive/2026-11-original-plan/` (Blueprint pp. 2 and 4; Execution Guide W1–W5 and p. 16).

**Scope of this plan:** Part 1 = P0, P1 and P1.5 (the critical path to 31 Dec). **Part 2** = P2–P6 in `docs/superpowers/plans/2026-12-02-efc-build-plan-p2-p6.md` (Tasks 19–46). The roadmap table at the end is the summary.

## Global Constraints

- Python pinned to `>=3.12,<3.13` via uv (host has 3.14; do not use it).
- Disclaimer string, verbatim, on README, every report, export and app page: `Educational project. Personal paper portfolio. Not investment advice.`
- No full articles or transcripts stored: extracted fields and quotes ≤ 300 characters only.
- Every table row carries `as_of` (when the fact became known) and/or `downloaded_at`.
- No network or LLM calls in tests or CI; tests use synthetic fixtures in `tests/fixtures/`.
- Never read `data/` files or DuckDB contents into Claude Code context in bulk; use `efc db summary` (Task 2).
- `data/`, `.env`, `live/snapshots/`, `research/private/`, `config/coverage.yaml` are git-ignored.
- Old docs in `docs/archive/` are read-only.
- v1 constraints (exact): long-only; weights sum to 1; single stock ≤ 0.10; sector ≤ 0.25; portfolio beta to Nifty 100 in [0.85, 1.15]; ex-ante tracking error ≤ 0.06 annualised; turnover ≤ 0.30 per month (one-way); position ≤ 5% of 20-day average traded value at notional NAV; 20–30 names.
- Estimation window 60 months (min 36 to include a stock); τ = 0.05; Ledoit–Wolf covariance for optimisation; market proxy Nifty 100 TRI; notional NAV ₹1,00,00,000.
- Recon tolerances: betas/alphas 0.001; weights 0.005; BL posterior 1e-4.
- Live record: B's method frozen on 31 Dec 2026; any later change is a new named book, never an edit to B.

## Review Focus

1. **Rebalance day with stale or missing data** (NSE holiday, PC was off, download failed) → the cycle stops before trading, logs `STALE_DATA`, alerts, and the catch-up run trades only once fresh data exists. Test in Task 18.
2. **Unadjusted split/bonus** (fake |monthly return| > 50%) → row flagged in `data_flags`, stock excluded from that month's estimation until reviewed. Test in Task 7.
3. **Optimiser infeasible** under the full constraint set → documented relaxation order (TE, then beta band, then turnover), each relaxation logged; if still infeasible, hold previous weights. Never crash, never trade an invalid book. Test in Task 13.
4. **LLM failure** (invalid JSON after retries, Pro limit hit, login expired, Ollama down) → `LLMUnavailable` raised, gateway tries the tier's fallback provider, and callers can catch it and continue without AI. Test in Task 3.
5. **Renamed/merged symbols and short histories** (e.g. HDFC → HDFCBANK, Jul 2023; stocks with < 36 months) → symbol map resolves history; short-history stocks excluded from SCL and covariance, not filled. Tests in Tasks 5 and 9.

---

## File Structure

```
efficient-frontier-capital/
├── CLAUDE.md  README.md  pyproject.toml  uv.lock  .env.example  .gitignore
├── docker-compose.yml  Dockerfile
├── config/
│   ├── settings.yaml          # paths, NAV, windows, τ, limits, schedule
│   ├── llm.yaml               # tiers → provider:model, fallbacks, budget
│   └── coverage.example.yaml  # committed template; coverage.yaml is private
├── docs/
│   ├── archive/2026-11-original-plan/   # old Claude outputs, untouched
│   ├── superpowers/specs/ plans/
│   └── decisions.md           # fixed parameters, dated, before results
├── src/efc/
│   ├── config.py  db.py  cli.py  audit.py
│   ├── data/      schema.sql universe.py membership.py prices.py benchmark.py factors.py load.py checks.py
│   ├── llm/       base.py gateway.py cache.py usage.py providers/{fake,ollama,claude_sdk,claude_api}.py
│   ├── quant/     scl.py capm.py factor_model.py momentum.py
│   ├── portfolio/ risk_models.py frontier.py tangency.py cal.py market_weights.py equilibrium.py black_litterman.py optimiser.py
│   ├── execution/ costs.py broker.py
│   ├── risk/      limits.py
│   ├── performance/ measures.py bootstrap.py attribution.py factsheet.py
│   ├── backtest/  walkforward.py
│   └── live/      snapshot.py hashlog.py jobs.py scheduler.py
├── excel/         build_twin.py recon.py   (efc_twin.xlsx generated, git-ignored)
├── tests/         fixtures/ + one test file per module
└── .github/workflows/ci.yml
```

---

## P0 Foundation

### Task 1: Repo, environment, CI, disclaimer

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `README.md` (stub), `src/efc/__init__.py`, `tests/test_smoke.py`, `.github/workflows/ci.yml`

**Interfaces:**
- Produces: importable package `efc`; `efc.__version__ = "0.1.0"`; `efc.DISCLAIMER: str` (exact string from Global Constraints).

- [ ] **Step 1:** `git init` in the project root (folder already holds `docs/`, `CLAUDE.md`). `uv init --package --name efc --python 3.12`; add deps from Tech Stack; dev deps `pytest ruff`.
- [ ] **Step 2: Write the failing test**
```python
def test_package_and_disclaimer():
    import efc
    assert efc.__version__ == "0.1.0"
    assert efc.DISCLAIMER == "Educational project. Personal paper portfolio. Not investment advice."
```
- [ ] **Step 3:** Run `uv run pytest tests/test_smoke.py -v` → FAIL. Implement. Run → PASS.
- [ ] **Step 4:** CI: on push, `uv sync --frozen`, `uv run ruff check`, `uv run pytest -q`. README stub: pitch, principle, disclaimer at top, empty "Limitations" heading.
- [ ] **Step 5:** Commit `chore: scaffold efc package, CI and disclaimer`. Create the GitHub repo (public, per spec) only when Sudhanshu confirms the name; push.

### Task 2: Config, DuckDB schema, audit log

**Files:**
- Create: `config/settings.yaml`, `src/efc/config.py`, `src/efc/db.py`, `src/efc/data/schema.sql`, `src/efc/audit.py`, `src/efc/cli.py`
- Test: `tests/test_config_db.py`

**Interfaces:**
- Produces: `efc.config.get_settings() -> Settings` (pydantic-settings; YAML + env override `EFC_*`); `efc.db.connect(path: Path | None = None) -> duckdb.DuckDBPyConnection` (applies schema idempotently); `efc.audit.log(con, step: str, cycle_date: date, inputs: dict, outputs: dict, status: str) -> None`; CLI `efc db init`, `efc db summary` (row counts + min/max date per table, nothing else).
- Tables (each with `as_of TIMESTAMP` and/or `downloaded_at TIMESTAMP`): `symbol_map, membership, prices_daily, returns_monthly, benchmark, factors, rf, data_flags, scl, capm, factor_loadings, momentum, covariance, market_weights, equilibrium, views, decisions, weights, orders, trades, positions, cash, nav, llm_cache, llm_usage, audit_log, live_snapshots`.

- [ ] **Step 1: Failing tests**
```python
def test_settings_values(): s = get_settings(); assert s.tau == 0.05 and s.limits.max_stock == 0.10 and s.limits.max_sector == 0.25 and s.nav_inr == 10_000_000
def test_env_override(monkeypatch): monkeypatch.setenv("EFC_TAU", "0.025"); assert get_settings().tau == 0.025
def test_schema_idempotent(tmp_path): con = connect(tmp_path/"t.duckdb"); connect(tmp_path/"t.duckdb"); assert "audit_log" in {r[0] for r in con.execute("show tables").fetchall()}
def test_audit_roundtrip(tmp_path): ...  # log one row, read it back, inputs JSON equal
```
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS. Commit `feat: config, duckdb schema, audit log`.

### Task 3: LLM gateway core (cache, usage, fallback, fake provider)

**Files:**
- Create: `config/llm.yaml`, `src/efc/llm/base.py`, `gateway.py`, `cache.py`, `usage.py`, `providers/fake.py`
- Test: `tests/test_llm_gateway.py`

**Interfaces:**
- Produces:
  - `class Provider(Protocol): name: str; def complete(self, model: str, system: str, messages: list[dict], json_schema: dict | None) -> Completion`
  - `Completion(text: str, input_tokens: int, output_tokens: int, model: str, provider: str)`
  - `class LLMUnavailable(Exception)`
  - `efc.llm.generate(tier: str, system: str, messages: list[dict], schema: type[BaseModel]) -> BaseModel`
  - `efc.llm.generate_text(tier: str, system: str, messages: list[dict]) -> str`
  - `config/llm.yaml`: tiers `triage, analyst, advocate, writer`, each `{provider, model, fallback: [provider:model], max_retries: 2}`; `monthly_token_budget`; env `EFC_LLM_PROVIDER` forces all tiers to one provider.
- Behaviour: cache key = sha256(provider, model, system, messages, schema JSON, `prompt_version`); hit → no provider call. Invalid JSON → retry with the validation error appended, up to `max_retries`, then next fallback; all exhausted → `LLMUnavailable`. Every real call writes `llm_usage` (date, tier, provider, model, tokens, latency_ms, cost_inr=0 for plan/local).

- [ ] **Step 1: Failing tests** (all with `FakeProvider` scripted responses):
```python
def test_valid_json_parsed(): assert generate("triage", ..., schema=Label).type == "results"
def test_retry_then_success(): fake.script(["not json", '{"type":"results"}']); assert generate(...).type == "results"; assert fake.calls == 2
def test_fallback_on_unavailable(): primary.raise_unavailable(); assert generate(...) ; assert backup.calls == 1
def test_all_fail_raises(): with pytest.raises(LLMUnavailable): generate(...)
def test_cache_hit_skips_provider(): generate(...); generate(...); assert fake.calls == 1
def test_env_forces_provider(monkeypatch): monkeypatch.setenv("EFC_LLM_PROVIDER","fake2"); generate(...); assert fake2.calls == 1
def test_usage_logged(): generate(...); assert con.execute("select count(*) from llm_usage").fetchone()[0] == 1
```
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS. Commit `feat: llm gateway with cache, retries, fallback, usage log`.

### Task 4: Ollama and Claude providers, smoke CLI, Docker

**Files:**
- Create: `src/efc/llm/providers/ollama.py`, `claude_sdk.py`, `claude_api.py`, `Dockerfile`, `docker-compose.yml`, `.env.example` entries
- Test: `tests/test_providers.py` (httpx mocked; SDK mocked)

**Interfaces:**
- Consumes: `Provider`, `Completion`, `LLMUnavailable` (Task 3).
- Produces: `OllamaProvider(base_url=settings.ollama_url)` using `POST /api/chat` with `format=<json_schema>`, `stream=false`; `ClaudeSDKProvider` using `claude-agent-sdk` `query()` with no API key (Pro plan login), JSON enforced by instruction + validation; `ClaudeAPIProvider` (Anthropic SDK, disabled unless `ANTHROPIC_API_KEY` set). CLI `efc llm smoke --provider {ollama,claude_sdk,claude_api}` returns a validated `SmokeAnswer(answer: int)` for "2+3".
- Docker: service `app` built from `Dockerfile` (uv, Python 3.12), volume-mounts `./data`, `./config`, `./live`; joins an external network shared with the existing `ollama` container; `OLLAMA_URL=http://ollama:11434`. Do not recreate or modify the user's `ollama` container; only `docker network connect` it.

- [ ] **Step 1: Failing tests:** Ollama connection refused → `LLMUnavailable`; Ollama returns schema JSON → `Completion` with token counts from `prompt_eval_count`/`eval_count`; SDK raising auth/limit error → `LLMUnavailable` with reason `claude_login_or_limit`.
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS.
- [ ] **Step 3: Manual verification on the PC** (Sudhanshu or a Remote Control session): `docker start ollama`; `docker exec ollama ollama pull qwen3:4b` (or another ~3–8B model; record choice in `docs/decisions.md`); `uv run efc llm smoke --provider ollama` → `answer=5`; `uv run efc llm smoke --provider claude_sdk` → `answer=5`. Then the same two from inside `docker compose run app`. If `claude_sdk` cannot authenticate inside the container, record that and set the scheduler to run Claude-tier steps on the host (spec §2).
- [ ] **Step 4:** Commit `feat: ollama and claude providers, smoke cli, docker compose`.

---

## P1 Data and theory core

### Task 5: Universe and symbol map

**Files:** Create `src/efc/data/universe.py`; Test `tests/test_universe.py`, `tests/fixtures/nifty100_sample.csv`

**Interfaces:**
- Produces: `load_constituents(csv_path) -> pd.DataFrame[symbol, company, industry]`; `to_yf(symbol: str) -> str` (`"TCS" -> "TCS.NS"`); `resolve(symbol: str, on: date, con) -> str` using `symbol_map(old_symbol, new_symbol, effective_date, reason)`.

- [ ] **Step 1: Failing tests:** `to_yf("M&M") == "M&M.NS"`; `resolve("HDFC", date(2023,8,1)) == "HDFCBANK"` and `resolve("HDFC", date(2023,6,1)) == "HDFC"`; industry column maps to a `sector` used by the 25% cap.
- [ ] **Step 2:** Implement (constituents CSV from niftyindices.com, saved under `data/raw/` with download date). Run → PASS. Commit.

### Task 6: Point-in-time membership (timeboxed)

**Files:** Create `src/efc/data/membership.py`; Test `tests/test_membership.py`

**Interfaces:**
- Produces: `members_on(d: date, con) -> list[str]`; table `membership(symbol, from_date, to_date)`; `membership_mode: "point_in_time" | "current_only"` recorded in `decisions`.

- [ ] **Step 1: Failing tests:** fixture with an inclusion on 2016-03-31 and an exclusion on 2019-09-27 → `members_on(2016-06-30)` contains the included stock; `members_on(2020-01-31)` excludes the dropped one.
- [ ] **Step 2:** Implement from NSE index-review circulars back to 2012. **Timebox: one working session.** If it overruns, ship `current_only`, add the survivorship bias to README Limitations, and open a P5 task to finish it before the ablation. Commit.

### Task 7: Prices, returns, data flags

**Files:** Create `src/efc/data/prices.py`, `src/efc/data/checks.py`; Test `tests/test_prices.py`

**Interfaces:**
- Produces: `class PriceSource(Protocol): def daily(self, tickers: list[str], start: date, end: date) -> pd.DataFrame[date, ticker, adj_close, close, volume]`; `YFinanceSource` (default; paid vendor added later behind the same protocol); `monthly_returns(daily) -> pd.DataFrame[month_end, symbol, ret]` (calendar month-end labels, simple returns); `flag_outliers(returns, threshold=0.50) -> pd.DataFrame` written to `data_flags`.

- [ ] **Step 1: Failing tests:** month-end labelling when the last trading day is the 29th; a −55% month is flagged and `estimation_mask` excludes it; no duplicate (month_end, symbol).
- [ ] **Step 2:** Implement; prices from 2011-01-01 for every symbol ever a member; raw files to `data/raw/prices/<download_date>/`. Run → PASS. Commit.

### Task 8: Benchmark TRI, IIMA factors, r_f, one-command refresh

**Files:** Create `src/efc/data/benchmark.py`, `factors.py`, `load.py`; Test `tests/test_data_load.py`

**Interfaces:**
- Produces: `benchmark(month_end, tri, ret)`; `factors(month_end, mkt_rf, smb, hml, wml)` in **decimals**; `rf(month_end, rf_monthly)` (source recorded in `decisions`: IIMA r_f or RBI 91-day converted as `(1+y)^(1/12)-1`); CLI `efc data refresh` rebuilds every table from `data/raw/` + fresh downloads and stamps `downloaded_at`.

- [ ] **Step 1: Failing tests:** percent input `1.25` stored as `0.0125`; factor, rf and return month-ends align exactly; deleting the DB and running `refresh` against fixtures twice yields identical table hashes; cap-weighted fixture panel return within 0.5pp of fixture TRI.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 9: SCL, CAPM/SML, four-factor, momentum

**Files:** Create `src/efc/quant/scl.py`, `capm.py`, `factor_model.py`, `momentum.py`; Test `tests/test_quant.py`

**Interfaces:**
- Produces: `scl(excess_i: pd.Series, excess_m: pd.Series) -> SCLResult(alpha, beta, r2, t_alpha, t_beta, resid_sd, n)` (statsmodels OLS, HAC maxlags=3); `run_scl(con, as_of: date, window=60, min_obs=36) -> pd.DataFrame`; `capm_expected(beta, rf, mrp) -> float`; `sml_alpha(realised, expected)`; `four_factor(excess_i, factors) -> FFResult(alpha, b_mkt, s_smb, h_hml, w_wml, t-stats, r2)`; `momentum_12_1(returns, as_of) -> pd.Series` (months t−12..t−2).

- [ ] **Step 1: Failing tests:**
```python
def test_scl_recovers_beta(): r_m = rng.normal(0.01,0.05,120); r_i = 0.01 + 1.2*r_m + rng.normal(0,0.01,120); assert abs(scl(r_i, r_m).beta - 1.2) < 0.05
def test_short_history_excluded(): assert "NEWCO" not in run_scl(con, as_of, min_obs=36).index
def test_momentum_no_lookahead(): assert momentum_12_1(rets, as_of=date(2020,12,31)) unchanged when 2020-12 return is altered
def test_four_factor_recovers(): synthetic loadings (1.0, 0.5, -0.3, 0.2) recovered within 0.05
```
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 10: Excel twin part 1 and reconciliation framework

**Files:** Create `excel/build_twin.py`, `excel/recon.py`; Test `tests/test_recon.py`

**Interfaces:**
- Consumes: `run_scl` (Task 9).
- Produces: `build_twin(con, symbols: list[str], as_of) -> Path` writing `excel/efc_twin.xlsx` with live formulas (SLOPE, INTERCEPT, RSQ, LINEST, CAPM column, SML chart) for 15 stocks across sectors; `recon(metric, python_vals: dict, excel_vals: dict, tol) -> list[ReconRow]` appended to `docs/recon_log.csv` (date, step, metric, item, python, excel, abs_diff, tol, PASS/FAIL). Excel values are read after recalculation via LibreOffice headless (`soffice --headless --convert-to xlsx`) in Docker; if unavailable on host, document the manual "open, save, run recon" path.

- [ ] **Step 1: Failing test:** `recon` marks 1.0473 vs 1.0471 PASS at tol 0.001 and 1.0473 vs 1.0450 FAIL.
- [ ] **Step 2:** Implement; run on real data → all 15 betas and alphas PASS. Commit.

### Task 11: Covariance, frontier, tangency, CAL

**Files:** Create `src/efc/portfolio/risk_models.py`, `frontier.py`, `tangency.py`, `cal.py`; Test `tests/test_frontier.py`

**Interfaces:**
- Produces: `sample_cov(rets) -> pd.DataFrame` (n−1, annualised ×12); `ledoit_wolf_cov(rets)` (PyPortfolioOpt `CovarianceShrinkage`); `frontier(mu, cov, sectors, limits, n_points=25) -> pd.DataFrame[target, sigma, weights]` (cvxpy); `tangency(mu, cov, rf, sectors, limits) -> Portfolio(weights, exp_ret, sigma, sharpe)` (variable-substitution form); `cal_allocations(port, rf, A=(2,4,8), cap_y=1.0) -> pd.DataFrame[A, y_star, exp_ret, sigma]`.

- [ ] **Step 1: Failing tests:** every frontier point satisfies sum=1, w ≥ 0, w ≤ 0.10, sector ≤ 0.25; tangency Sharpe ≥ every frontier point's Sharpe − 1e-6; tangency matches PyPortfolioOpt `max_sharpe` with the same bounds to 0.005 per weight; `y_star` for A=4 equals `(E-rf)/(4σ²)` capped at 1.0; Ledoit–Wolf condition number < sample's.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 12: Market weights, equilibrium Π, Black–Litterman

**Files:** Create `src/efc/portfolio/market_weights.py`, `equilibrium.py`, `black_litterman.py`; Test `tests/test_bl.py`

**Interfaces:**
- Produces: `market_weights(con, as_of) -> pd.Series` (method recorded in `decisions`; default latest shares outstanding × historical price, bias noted in Limitations); `implied_lambda(mkt_excess_rets) -> float` = mean/var annualised; `implied_returns(cov, w_mkt, lam) -> pd.Series` (Π = λΣw); `ViewSpec(kind: Literal["absolute","relative"], long: list[str], short: list[str], q: float, confidence: float)`; `views_to_pq(views, assets) -> (P, Q)`; `idzorek_omega(views, cov, pi, tau) -> np.ndarray`; `bl_posterior(pi, cov, P, Q, omega, tau=0.05) -> pd.Series`.

- [ ] **Step 1: Failing tests:**
```python
def test_no_views_returns_pi(): assert np.allclose(bl_posterior(pi, cov, empty_P, empty_Q, empty_omega), pi)
def test_matches_pypfopt(): # one absolute (TCS +2%, 60%) + one relative (INFY over WIPRO 3%, 40%)
    assert np.allclose(ours, BlackLittermanModel(cov, pi=pi, P=P, Q=Q, omega="idzorek", view_confidences=[.6,.4], tau=.05).bl_returns(), atol=1e-4)
def test_unconstrained_pi_recovers_market(): assert np.allclose(np.linalg.solve(lam*cov, pi), w_mkt, atol=1e-6)
def test_full_confidence_hits_view(): 100% confidence absolute view → posterior for that asset == q within 1e-4
```
- [ ] **Step 2:** Implement by hand (numpy), PyPortfolioOpt only in tests. Run → PASS. Commit.

### Task 13: Constrained optimiser (v1 limits)

**Files:** Create `src/efc/portfolio/optimiser.py`; Test `tests/test_optimiser.py`

**Interfaces:**
- Consumes: `ledoit_wolf_cov`, `bl_posterior`, betas from `run_scl`, sectors, liquidity (20-day avg traded value from `prices_daily`).
- Produces: `optimise(mu, cov, betas, sectors, w_bench, w_prev, adv_inr, settings) -> OptResult(weights, status: "optimal"|"relaxed"|"held", relaxations: list[str])`. Name count via pre-screen to top 40 by `mu − rf` then minimum-weight threshold 0.02 and re-optimise (documented in README).

- [ ] **Step 1: Failing tests:** all Global-Constraint limits hold on a 60-asset synthetic case; 20 ≤ names ≤ 30; **infeasible case** (beta band impossible) → relaxations logged in order `["tracking_error","beta_band","turnover"]` or `status="held"` with `weights == w_prev`; no exception.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 14: Indian costs, hard limits, paper broker (pulled forward)

**Files:** Create `src/efc/execution/costs.py`, `broker.py`, `src/efc/risk/limits.py`; Test `tests/test_execution.py`

**Interfaces:**
- Produces: `cost_inr(side: Literal["buy","sell"], value_inr: float, rates: CostRates) -> float` (delivery STT, stamp duty on buy, exchange txn fee, SEBI fee, GST on brokerage+fees, slippage bps; `CostRates` in `config/settings.yaml` with `verified_on` date, checked against official sources when this task runs); `check_limits(weights, betas, sectors, adv, settings) -> LimitReport(passed: bool, breaches: list[str])`; `rebalance(con, book: str, target: pd.Series, decision_ts: datetime) -> list[Trade]` — blocked if `check_limits` fails; whole shares on notional NAV; fills at next available open after `decision_ts`; writes orders, trades, positions, cash, nav.

- [ ] **Step 1: Failing tests:** cost for a ₹1,00,000 buy equals a hand calculation from the fixture rates; round trip lands in 0.25–0.35% with default rates; a 12% single-stock target → `passed=False`, no trades; NAV identity `nav == cash + Σ qty×price` after a rebalance; fill price is the next day's open, not the decision-day close.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 15: Walk-forward backtest, strategies A and B

**Files:** Create `src/efc/backtest/walkforward.py`; Test `tests/test_walkforward.py`

**Interfaces:**
- Consumes: Tasks 6–14.
- Produces: `run_strategy(con, name: Literal["A","B"], start=date(2012,1,31), end, freq="M") -> pd.DataFrame[month_end, nav_gross, nav_net, turnover]`; B = BL with no views + `optimise` + `rebalance` costs, using only data with `as_of ≤ decision date`; A = Nifty 100 TRI. Rebalance frequency for backtests fixed in `docs/decisions.md` before the first run (default monthly).

- [ ] **Step 1: Failing test:** poison test — set a future month's returns to NaN-sentinel; any read of them raises; the run completes, proving no look-ahead.
- [ ] **Step 2:** Implement; run on real data; save NAVs. Commit.

### Task 16: Performance desk and factsheet v1

**Files:** Create `src/efc/performance/measures.py`, `bootstrap.py`, `attribution.py`, `factsheet.py`; Test `tests/test_measures.py`

**Interfaces:**
- Produces: `measures(r_p, r_m, rf) -> dict` (ann. return ×12, σ ×√12, Sharpe, Sortino, Treynor, Jensen α + t, M², IR, TE, max drawdown, turnover); `sharpe_ci(r_p, rf, n_boot=5000, block=6, level=0.90) -> (lo, hi)` (stationary bootstrap); `attribution(r_p, factors) -> FFResult`; `factsheet(con, book, as_of) -> Path` (`reports/factsheet_<book>_<yyyymm>.html`, Plotly, disclaimer footer).

- [ ] **Step 1: Failing tests:** every measure on a hand-computed 12-month toy series matches to 1e-6; Sharpe CI contains the point estimate; factsheet HTML contains the disclaimer string.
- [ ] **Step 2:** Implement. Run → PASS. Commit.

### Task 17: Excel twin parts 2–3 and reconciliation

**Files:** Modify `excel/build_twin.py`; Test reuse `tests/test_recon.py`

- [ ] **Step 1:** Add tabs: covariance (COVARIANCE.S / MMULT), frontier and tangency (Solver set-up documented; Solver run manually once), CAL + three clients, BL with the two Task-12 views (MMULT, MINVERSE), performance table for B.
- [ ] **Step 2:** Run recon: tangency σ and Sharpe, then weights (0.005), y* (0.001), BL posterior (1e-4), Sharpe/Treynor/Jensen (0.001). All PASS → commit `feat: excel twin parts 2-3 reconciled`.

---

## P1.5 Live clock (protected: 31 Dec 2026)

### Task 18: Freeze B, weekly job, tamper-evident snapshots

**Files:** Create `src/efc/live/snapshot.py`, `hashlog.py`, `jobs.py`, `scheduler.py`, `docs/decisions.md`; Test `tests/test_live.py`

**Interfaces:**
- Consumes: `optimise`, `rebalance`, `check_limits`, data refresh.
- Produces: `weekly_b(con, run_ts) -> JobResult(status: "traded"|"stale_data"|"held", snapshot_path)`; `snapshot(con, book, ts) -> Path` (`live/snapshots/<book>_<yyyy-mm-dd>.json`, canonical JSON: weights, positions, cash, nav, params hash, code git SHA); `commit_hash(path) -> str` appends `date,book,sha256` to `track-record/hashes.csv` in the separate public repo and pushes; `scheduler.main()` APScheduler (Asia/Kolkata) with NSE holiday calendar: daily refresh 18:30 IST, B rebalance Monday 09:00 IST using data as of the prior close; missed jobs run on next start.
- Scorecard rules (spec §5.6) and every Execution Guide p. 16 parameter written into `docs/decisions.md` with today's date before the first live run.

- [ ] **Step 1: Failing tests:** latest price older than the last NSE trading day → `status="stale_data"`, no trades, audit row, alert stub called; same snapshot content → same sha256; re-running `weekly_b` for the same date is idempotent (no duplicate trades).
- [ ] **Step 2:** Implement. Run → PASS.
- [ ] **Step 3:** Run `weekly_b` once on 31 Dec 2026 after close; snapshot written; hash pushed to the public track-record repo. Verify the GitHub commit timestamp. Record "B live from 2026-12-31" in README.
- [ ] **Step 4:** Commit `feat: live clock for strategy B`.

---

## Roadmap P2–P6 (detailed in Part 2)

| Phase | Tasks (in order) | Done when |
|---|---|---|
| **P2 Research desk** | Fundamentals adapter (paid vendor chosen + documented free fallback) → `research/model_builder.py` (Excel 3-statement + DCF with CAPM-based WACC + peers + bear/base/bull, assumption cells marked) → report templates (initiation, buy-side memo with kill criteria, earnings preview/review) + AI drafting via `writer`/`analyst` tiers → thesis tracker (KPIs, catalysts, kill-criteria alerts) → human view entry (CLI + later UI) with `p_hit`, locked timestamp | 8 coverage models generated; 1 initiation + 2 memos signed off; first human views in `views` |
| **P3 AI desks** | Intake (NSE/BSE filings, transcripts, RSS; quotes ≤ 300 chars) → rules triage → event labelling (`triage` tier, Ollama) → View schema with `source_type, model_id, provider, prompt_version, p_hit` → sector analysts → devil's advocate → view checks (quote found, as_of, \|Q\| ≤ 0.08 per 3m, merge, 30-day decay) → momentum view → views→BL → masking (`mode='backtest'`) → eval sets for Claude vs Ollama | A week of sourced AI views; eval accuracy per provider recorded |
| **P4 Risk, CIO, ops** | VaR (historical, then parametric), stress (Mar 2020, 2008, 2013, sector shock), drawdown/exposures/concentration → compliance (restricted list, public-data rule, audit completeness, veto) → CIO state machine (idempotent per cycle_date, step) → IC memo → scheduler jobs for intake and committee → Telegram alerts → Pro-limit degradation path | One unattended weekly cycle with clean audit log |
| **P5 Evidence** | Close membership gap if `current_only` → masked historical labelling 2023–26 (spread over days on Pro) → ablation A–E after costs → four-factor check on D/E → deflated Sharpe + leakage audit → live books H and H+E → per-source scorecard (hit rate, Brier on `p_hit`, calibration) → honest results note | `backtests/results.md` written either way |
| **P6 Interfaces + showcase** | Streamlit (Fund, Research, Views & Debate, Risk Room, IC Archive, Scorecard, Theory Lab) → showcase mode (masked tickers, ≥ 3-month delay, banner) → Excel IC pack → MCP server (`why_held, exposures, last_rebalance, view_history, scorecard`) → monthly letter (approve before save) → README, write-up, demo script, LinkedIn export | Screen-shareable demo; LinkedIn-safe export |

Safe to postpone: MCP server, Theory Lab, parametric VaR, banking coverage, demo polish. Never cut: list in spec §7.
