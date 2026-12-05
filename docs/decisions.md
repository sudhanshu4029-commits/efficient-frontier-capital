# Decisions (fixed parameters, dated, recorded before results)

Educational project. Personal paper portfolio. Not investment advice.

Rule: never change a value here without adding a new dated row and, for live books, a new book name.

| Date | Key | Value | Why / note |
|---|---|---|---|
| 2026-12-02 | ollama_triage_model | `qwen3:4b` (think=false, temperature 0) | Smallest model that returned valid schema JSON on the CPU-only box; 2.5 GB fits beside the app in 15.5 GB RAM. `qwen2.5:7b` was already installed and stays as an option. Re-check with the P3 eval set. |
| 2026-12-02 | claude_tiers_model | `claude-sonnet-5-5` for analyst, advocate, writer | Pro plan limits are tight. One-line switch in `config/llm.yaml`. |
| 2026-12-02 | claude_sdk_in_container | Works: Pro login mounted read-only from `%USERPROFILE%\.claude\.credentials.json` | `efc llm smoke --provider claude_sdk` → answer=5 inside `docker compose run app`. If the token expires inside the container, the gateway raises `LLMUnavailable` and falls back; fix is to re-login on the host. |
| 2026-12-02 | membership_mode | `current_only` | Timeboxed fallback per plan Task 6. Point-in-time loader built and tested; changes file from NSE circulars (2012–2026) to be filled in P5 before the ablation. Backtests until then carry survivorship bias (README Limitations). |
| 2026-12-02 | claude_credentials_mount | Long-syntax bind, read-only, `create_host_path: false` | A logged-out host makes compose fail loudly instead of creating a directory. Open risk: an OAuth refresh inside the container cannot be saved and may rotate the host token; if host `claude` logins start expiring, switch Claude-tier steps to run on the host (spec §2). |
| 2026-12-02 | rf_source | IIMA `RF` (monthly, percent → decimal); months after the last IIMA release carried forward and flagged `rf_carried_forward` | IIMA file ends 2025-12, so 2026 months use Dec-2025 r_f until the next release or an RBI 91-day series is added (convert as `(1+y)^(1/12)-1`). |
| 2026-12-02 | factors_source | IIMA four factors, survivorship-bias-adjusted monthly file | Decimals; month labels → calendar month-end. |
| 2026-12-02 | benchmark_source | `price_index_proxy` (^CNX100 price index via yfinance) until a Nifty 100 TRI CSV from niftyindices.com is placed in `data/raw/benchmark/<date>/` | Refresh prefers a real TRI file automatically. The proxy understates the benchmark by the dividend yield (~1.2–1.5%/yr); every result built on it says so. |
| 2026-12-02 | outlier_threshold | \|monthly return\| > 50% → `data_flags`, excluded from estimation until `reviewed = true` | First refresh flagged 48 stock-months (mostly Adani group, IDEA); they look genuine and await review. |
| 2026-12-02 | market_weights_method | latest shares outstanding (yfinance) × close on/before as_of, over members | Bias noted in README Limitations. |
| 2026-12-02 | bl_omega | Idzorek closed form ω_k = τ·(1−c)/c·p_kΣp_k' ; τ = 0.05 | Matches PyPortfolioOpt to 1e-4 (test). |
| 2026-12-02 | cost_rates | STT 0.1% buy+sell; stamp 0.015% buy; NSE txn 0.00297%; SEBI ₹10/crore; GST 18% on brokerage+exchange+SEBI; brokerage 0; DP ₹15.93 per scrip per sell; slippage 5 bps/side → round trip ≈ 0.34% on ₹1 lakh | Checked 2 Dec 2026 against broker and NSE levy pages (Zerodha charges, Rupeezy NSE charges, Navia on Finance Act 2026: delivery STT unchanged). One source listed NSE at 0.00035%; the higher 0.00297% is used (conservative). |
| 2026-12-02 | fills | Next available open after the decision time (a decision before 09:15 IST fills at that day's open); whole shares; 0.5% cash buffer | Positions marked at the fill day's close. |
| 2026-12-02 | price_history_start | 2006-01-01 (was 2011-01-01 in the plan) | B's backtest starts Jan 2012 with a 60-month window, which needs data from Jan 2007. |
| 2026-12-02 | backtest_rebalance | Monthly, decision at each month-end using data ≤ that month-end; weights earn the next month's returns | Fixed before the first backtest run. |
| 2026-12-02 | backtest_costs | Weight-based simulation: traded value = NAV × \|Δw\| per name (drift-adjusted), each side costed with `cost_inr` | The live book uses the share-level paper broker instead. |
| 2026-12-02 | implied_lambda_floor | λ = max(implied λ from 60 months of market excess returns, 1.0) | A falling market makes implied λ ≤ 0, which flips Π's sign; the floor keeps Π economically sensible. |
| 2026-12-02 | covariance_unbalanced | Ledoit–Wolf on 60-month excess returns, each stock demeaned on its own months, missing months set to its mean (0 after demeaning) | Lets stocks with 36–59 months enter; slightly understates their variance. |
| 2026-12-02 | daily_jump_flag | One-day \|adj_close move\| > 35% → `data_flags` kind `daily_jump_gt_35pct`, masked like the 50% monthly flag | P1 review: an unadjusted 1:1 bonus in an up month slips under the 50% monthly test. |
| 2026-12-02 | covariance_unbalanced (v2) | Demeaned returns scaled by sqrt(T/n_i) before Ledoit–Wolf, gaps then set to 0 | Replaces the v1 row above: keeps each stock's own-sample variance (v1 understated a 36-month stock's σ by ~23%). Set before B goes live. |
| 2026-12-02 | untradeable_names | Names whose liquidity cap is below the per-name floor are not candidates; held names with no price on the fill day are kept at their last close and not traded | Prevents a zero-ADV or suspended stock from freezing the book. |
| 2026-12-02 | incomplete_sessions | Price rows without open/close/adj_close are dropped at ingest | A refresh during market hours returned today's row with no close. |
| 2026-12-02 | incomplete_sessions (correction) | Same rule, corrected reason | The 1 Dec rows had no close because Yahoo had not published it yet at 02:30 IST on 2 Dec, 11 hours after the close; it was there by 11:00. During market hours Yahoo returns the live price as the close, so downloads now stop at the last finished session, and the scheduler retries at 20:30, 22:30 and 07:45. |
| 2026-12-02 | stale_data_rule | No decision unless ≥ 95% of members have a price for the last finished session and a share count, and the benchmark and r_f are complete through the last month-end. A refresh that would lose > 5% of symbols replaces nothing. | Set before B goes live. A partial download must never shrink the universe silently. |
| 2026-12-02 | live_turnover | 30% one-way **per calendar month**, shared by all weekly decisions (initial build exempt). Under 2% left: hold until next month. | Replaces "same cap per decision" below, which would have allowed about 30% a week and broken the v1 limit. |
| 2026-12-02 | live_marks | NAV every complete session at the close; dividends credited gross to cash on the ex-date; splits and bonuses change share counts on the ex-date | Needed for a fair comparison with a total-return index. Dividend tax is ignored. |
| 2026-12-02 | live_cadence | One B decision per ISO week, never while an earlier one is unfilled | A manual run and the scheduled run can't both decide. |
| 2026-12-02 | benchmark_tail | A TRI file is extended past its last date with the price index's daily returns until a newer TRI file is supplied; source shown as `niftyindices_tri+proxy_tail` | Otherwise an old TRI file would leave the live benchmark out of date. |
| 2026-12-02 | cost_rates (v2) | NSE transaction charge 0.00307%, DP ₹15.34 per scrip per sell; everything else as in `cost_rates` | Read on Zerodha's charges page on 2 Dec 2026. Replaces 0.00297% and ₹15.93: that row was based on search summaries, not on the pages themselves. NSE's own levy page timed out, so the exchange rate is confirmed by a broker's schedule only. |
| 2026-12-02 | nse_daily_files | NSE bhavcopy and index-close files for the last 5 sessions fill missing Yahoo values and replace any that differ by > 0.5%; the index close always comes from NSE | On 2 Dec Yahoo lacked the 1 Dec close for 17 of 100 members. Where both have a price they agree. |
| 2026-12-02 | unexplained_jump | A member's one-day move > 35% with no recorded split blocks B's decision until the split appears or the move is confirmed with `efc data review` | A bonus issue posted late would otherwise look like a 50% loss. |
| 2026-12-02 | fundamentals_source | Per-company Excel export in the Screener.in layout, dropped into `data/raw/fundamentals/`; no paid vendor. Free fallback: exchange XBRL filings and annual reports | A paid source needs Sudhanshu's approval. Filing dates come from `filing_dates.csv`; without one, SEBI's deadline (60 days for annual results and the March quarter, 45 for the other quarters). Capex = change in net block and CWIP + depreciation. |
| 2026-12-02 | dcf_inputs | Beta from the 60-month SCL; r_f = latest monthly rate annualised; equity risk premium = mean IIMA market premium over its whole history ×12 (8.6%, Nov 1993 to Dec 2025) | Fixed before any company is valued. Used only in company models, never in B. |
| 2026-12-02 | dcf_scenarios | Bear / bull shifts: growth ∓3 points, EBITDA margin ∓2 points, terminal growth −1 / +0.5 points | Starting values in blue cells; the analyst owns them. |
| 2026-12-02 | small_turnover_budget | If part of the month's 30% is already used and the remainder makes the problem infeasible, B holds until next month instead of relaxing limits | Review finding: a 2% remainder had let the optimiser drop every soft limit and buy 11%. |
| 2026-12-02 | unexplained_jump (extended) | The rule also covers held and target names when filling and marking: nothing is recorded or traded for that session until the split appears or the move is reviewed | A late-posted bonus issue would otherwise be booked as a loss and then multiply newly bought shares. |
| 2026-12-02 | event_label_eval | 40 invented filings. Claude Sonnet: relevance 100%, type 100%, materiality 83%, 3.1 s each. `qwen3:4b`: relevance 97.5%, type 91%, materiality 56% (it overrates, never underrates), 10.5 s each. Quotes: Claude copied all exactly; the local model garbled digits in 44%, so the stored quote is now always the matching passage of the filing itself | Claude wrote the set and its labels, so its own score is flattering; Sudhanshu should check them. **Triage model: `qwen3:4b`**, to save the Claude plan for analysis. Overrating costs extra analyst reading, not missed events. |
| 2026-12-02 | view_units | A view's q covers its horizon and is annualised (× 12 / horizon) for Black–Litterman. Absolute q = return beyond the CAPM (equilibrium) return, so Q = Π + q. Relative q = long minus short outright | Fixed before any book uses views; matches how hits are scored. |
| 2026-12-02 | momentum_view | Long top tenth, short bottom tenth of members by 12–1 momentum; q = 2% over 3 months, confidence 0.30, p_hit 0.55; recomputed at each decision | Values from the build plan; p_hit is my choice, made before any result. |
| 2026-12-03 | restricted_names | A name in `config/restricted.yaml` is treated as untradeable: never bought, and sold if held (compliance still vetoes a target that contains one). The list is empty | Set before B goes live, so adding a name later is not a change of method. |
| 2026-12-03 | decision_time | A decision's timestamp is read just before it is recorded. If a session closed while it was being computed, it is computed again | A decision can't fill at an open that had already passed. |
| 2026-12-03 | scorecard_details | A view is scored from the first close after entry to the last close of its horizon (or the day it was withdrawn). Absolute views: return minus r_f minus beta at entry × the index's realised excess return. An AI view cut by the devil's advocate counts once, with its own p_hit. Momentum views are scored from the decisions that used them | Set before any view exists. |
| 2026-12-03 | claude_for_every_desk | Filings: `claude-haiku-5-5`. Analysts, devil's advocate, memo and reports: `claude-opus-5-5`, fallback `claude-sonnet-5-5`. No fallback to the local model | Sudhanshu's choice, for accuracy. On the 40-filing set: Haiku 97.5% relevance, 100% type, 91% materiality; Sonnet 95 / 100 / 82; Opus 95 / 100 / 91; `qwen3:4b` 97.5 / 91 / 56. The set and labels are Claude's own. In a full rehearsal the local model made 10 of 10 views positive and called 9 of 9 objections strong. Replaces `ollama_triage_model`, `claude_tiers_model` and the triage choice in `event_label_eval`. |
| 2026-12-03 | claude_login_in_containers | `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`; the host's credentials file is no longer mounted | The normal login's access token lasts hours and is renewed by writing to that file, which a read-only copy can't do. Replaces `claude_sdk_in_container` and `claude_credentials_mount`. |
| 2026-12-03 | claude_rehearsal | 2 Dec's filings read again by Claude: 55 documents, 27 labelled, 21 duplicates skipped without a call; one view in the whole index (a 1% tilt to one name at 25% confidence, cut to 18%). About 113,000 tokens for the filings and 18,000 for analysts, advocate and memo. Monthly budget raised from 2 to 4 million tokens, alert at 80% | The local model had made 10 views from the same day. |
| 2026-12-03 | membership_mode (v2) | `point_in_time`, from `config/nifty100_changes.csv` (270 changes, each with its NSE release). Replaces `current_only` | Variant `B_pit` in the backtest; B's live rule (today's members) is the same. Share counts of past members are today's, as for current ones. |
| 2026-12-03 | ablation_windows | A, B and C over two windows with identical costs and limits: January 2012 to November 2026 (first return Feb 2012) and January 2023 to November 2026 (first return Jan 2023). C also gets the long window, which the plan did not ask for, because it needs no AI. D and E have no backtest until past filings are read (Task 37) | Set before C was run on the real data. B's results were already known. |
| 2026-12-03 | deflated_sharpe_trials | Trials = rows of `docs/variants.csv` with status `run`, without the index. Variance of the trials' Sharpe ratios = 1/(T−1), the sampling variance of a worthless strategy, because our few variants are too alike to estimate it | Set before C was run. |
| 2026-12-03 | factor_check_months | Four-factor regressions stop at the last month of the IIMA file (Dec 2025) | 2026 factors are not published yet. |
| 2026-12-03 | ai_history_test | No backtest of the AI books (D, E) on past filings; they are judged on the live record from 31 Dec 2026 only. Sudhanshu's choice | The model may remember 2023–26 even with names hidden, so the live record is stronger evidence. Reading every filing would take roughly 110 million tokens (one day's measured use × 965 sessions), and a quick search found no free bulk source. |
| 2026-12-03 | scorecard_details (v2) | Prices of every name in a view are kept after it leaves the index. A finished view with a name whose prices stop more than 10 days before the horizon ends is counted as `unscored`, not dropped or cut short. Until a total-return index is loaded, absolute views are measured against an index without dividends, which favours positive ones by roughly 0.3 points a quarter | P5 review, before any view was scored. |
| 2026-12-03 | membership_latest | A name that joined at the newest review in the changes file but is missing from NSE's current list stops being a member, even without a row for its exit | P5 review. Today's list always decides who is a member today. |
| 2026-12-03 | live_turnover (v2) | Same 30% one-way limit per calendar month, opened a quarter at a time: one quarter for each Monday so far, unused parts carried over within the month. If a week's slice can't meet the limits, the rest of the month's may be used before any limit is eased. Every book | In a 14-week replay book C used its whole month in the first decision and held in 9 of 14 weeks; an AI view in book E, which shares the momentum rule, would have waited behind it. Chosen for that reason, not for returns, and before any live decision. Proposed to Sudhanshu on 3 Dec; reversible until 31 Dec. |
| 2026-12-05 | live_evaluation | Monthly active return after costs of E − C, H − B and HE − C, reported quarterly from March 2027 with tracking error, information ratio and a 90% stationary-bootstrap interval (block 6, 5,000 draws). Views per source once ≥ 30 are scored: hit rate, Brier score against 0.25, calibration. A layer "adds value" only if its 90% interval lies above zero and its Brier score is below 0.25 on ≥ 30 scored views; otherwise "no evidence yet" | Fixed before the first live decision, so the test can't be chosen after the results. Proposed by Claude on 5 Dec, open to Sudhanshu's change until 31 Dec. |

## Execution Guide p. 16 parameters (fixed 2026-12-02, before B's first live run)

| Parameter | Value | Where |
|---|---|---|
| AI route | Claude Pro plan via Agent SDK (`claude_sdk`); Ollama `qwen3:4b` for triage and offline mode; `claude_api` off | `config/llm.yaml` |
| Risk-free series | IIMA `RF`, carried forward (flagged) past the last release | rows above |
| Market proxy | Nifty 100 TRI; ^CNX100 price-index proxy until the TRI CSV is supplied | rows above |
| Estimation window | 60 months, minimum 36 to include a stock | `config/settings.yaml` |
| Market risk premium | Not set separately: enters through implied λ = mean/var of the 60-month market excess return (floor 1.0) and Π = λΣw | `strategy_b.py` |
| Covariance estimator | Ledoit–Wolf (constant-variance target) for optimisation; sample covariance only in the Excel twin | `risk_models.py` |
| Single-stock and sector caps | 10% and 25% | settings |
| y* cap | y* ∈ [0, 1]: no borrowing, no shorting the risky portfolio | `cal.py` |
| Market-cap weight method | Latest shares outstanding × historical close (not free float) | rows above |
| λ estimation | From the market's excess return and variance, 60 months, floor 1.0 | rows above |
| τ | 0.05 | settings |
| Name count method | 20–30 long-only names: pre-screen, drop < 2%, re-solve with a per-name floor | README |
| Beta band | 0.85–1.15 to the Nifty 100 | settings |
| Tracking error target | ≤ 6% annualised, ex ante | settings |
| Turnover cap | 30% one-way per calendar month (rows `live_turnover` above) | settings |
| Liquidity cap | Position ≤ 5% of 20-day average traded value at notional NAV | settings |
| Backtest rebalance frequency | Monthly (live: weekly) | rows above |
| Bootstrap | Stationary block bootstrap, mean block 6 months, 5,000 draws, 90% interval | `bootstrap.py` |
| Devil's advocate confidence cut | AI views: strong ×0.5, moderate ×0.75, weak ×1.0; human views are never auto-cut (the counter-case is shown) | P3, per build plan Part 2 |
| View size cap | \|Q\| ≤ 8% per 3 months, scaled linearly by horizon / 3 | P3, per build plan Part 2 |
| Confidence decay | Idzorek confidence × 0.5^(age in days / 30) unless the view is refreshed | P3 |
| Transaction cost rates | Row `cost_rates` above (≈ 0.34% round trip on ₹1 lakh) | settings |
| Notional NAV | ₹1,00,00,000 | settings |

## Scorecard rules (spec §5.6, fixed 2026-12-02, before 31 Dec 2026)

- Every view records `horizon_months` and an explicit `p_hit` (probability the view is right) at entry, separate from the Idzorek confidence.
- **Hit:** the realised return over the horizon has the same sign as Q. Absolute views: stock return in excess of its CAPM expected return over the horizon. Relative views: long leg minus short leg (equal-weighted legs).
- **Brier score** = mean of (p_hit − hit)² per source; calibration curve by p_hit bucket (0.5–0.6, 0.6–0.7, 0.7–0.8, 0.8–1.0).
- Also per source: hit rate, average realised vs predicted Q. Sources: `human`, each AI desk, `quant`.
- A view is scored once, at the end of its horizon; a view withdrawn early is scored at withdrawal with its p_hit unchanged.

## Live book B (fixed 31 Dec 2026)

- B = Black–Litterman with no views (μ = Π) → constrained optimiser with all v1 limits → hard-limit check → paper broker with the cost model above. Weekly decision on the first trading day of each ISO week at 09:00 IST from the prior close; fills at that day's open, booked after the evening refresh. Stale data → no trade.
- The first decision is taken after the 31 Dec 2026 close (fills at the next open). Its snapshot SHA-256 is committed to the public track-record repo; the snapshot stays private.
- Any change to how B's weights are computed is a new, separately named book. VaR, stress, the CIO and alerts (P4) report on B but never change it.
