# CLAUDE.md — Efficient Frontier Capital

Educational project. Personal paper portfolio. Not investment advice.

A paper-traded Nifty 100 fund run like a real firm, built as Sudhanshu's equity-research portfolio piece. **People and AI propose, the math sizes, risk can veto.**

## Read first
- Design (the "why" and scope): `docs/superpowers/specs/2026-12-02-efc-rebuild-design.md`
- Build plan (current tasks): `docs/superpowers/plans/2026-12-02-efc-build-plan.md`
- Formulas, limits, leakage rules inherited from the original plan: `docs/archive/2026-11-original-plan/` (read-only; never edit or move files there)
- Fixed parameters: `docs/decisions.md`. Don't change a value there without adding a dated row and a new variant/book name.

## Non-negotiable rules
1. **LLMs never set weights, override a limit or place a trade.** They only extract facts, draft text and propose views in the `View` schema. All math, limits and trades are deterministic code.
2. **No source, no view. No timestamp, no data.** Every view has a source + quote found in the filing, and `as_of` < decision time. Every row has `as_of` and/or `downloaded_at`.
3. **No look-ahead, no survivorship.** Use only data known at decision time; point-in-time index membership; fills at the next available price.
4. **Costs in every result.** Never report a backtest or live number before costs.
5. **The live record is append-only.** Never edit or regenerate a past snapshot in `live/`. A method change = a new book name.
6. **Paper only.** No broker order placement. No public recommendations, target prices or current holdings anywhere (README, app showcase mode, LinkedIn exports). Disclaimer string above on every report, export and page.
7. **Copyright:** store extracted fields and quotes ≤ 300 characters, never full articles or transcripts.
8. **Old docs are read-only.** Never overwrite files in `docs/archive/`.

## Stack and layout
- Python 3.12 via uv (`uv run …`; the host also has 3.14 — don't use it). Package `src/efc/`, tests in `tests/`.
- DuckDB single file `data/efc.duckdb`. Config in `config/*.yaml`, secrets in `.env` (never committed).
- Runs in Docker Compose on a Windows 11 laptop (WSL2). The user's existing `ollama` container is CPU-only (no NVIDIA GPU, 15.5 GB RAM): only small ~3–8B models. Never recreate, delete or reconfigure that container; only connect it to the compose network.
- Scheduler: APScheduler in the app container, Asia/Kolkata, NSE holiday calendar. **No n8n.**

## LLM layer
- All model calls go through `efc.llm.generate(tier, …, schema=…)` / `generate_text`. Never import a provider SDK anywhere else.
- Tiers in `config/llm.yaml`: all on `claude_sdk` (Sudhanshu's **Claude Pro plan**, no API key), his choice on 3 Dec 2026 for quality: `triage` → Haiku; `analyst`, `advocate`, `writer` → Opus, with Sonnet as fallback. No fallback to Ollama. Containers sign in with `CLAUDE_CODE_OAUTH_TOKEN`. `claude_api` exists but is off unless `ANTHROPIC_API_KEY` is set.
- `EFC_LLM_PROVIDER=ollama` forces everything local. On `LLMUnavailable` (Pro limit, expired login, Ollama down) the cycle continues without AI views and logs it.
- Cache is always on; bump `prompt_version` when a prompt changes.

## Commands
- `uv run pytest -q` (all tests) · `uv run pytest tests/test_x.py::test_y -v` (one test) · `uv run ruff check --fix`
- `uv run efc db init` · `uv run efc db summary` · `uv run efc data refresh` · `uv run efc llm smoke --provider ollama|claude_sdk`
- `docker compose up -d app` · `docker start ollama`

## How to work here (token discipline)
- One plan task at a time: failing test → minimal code → pass → commit. Use the task's Interfaces block for names; don't invent new ones.
- Tests use synthetic fixtures in `tests/fixtures/`; **no network or LLM calls in tests or CI**.
- Never `cat`/read `data/`, raw downloads, DuckDB contents or generated `.xlsx`/`.html` into context. Use `efc db summary`, `head -5`, row counts or a targeted SQL query.
- Re-run only failing tests while fixing; full suite before commit.
- Keep files small and single-purpose; prefer editing over rewriting whole files.
- Math changes must keep the Excel recon passing (`excel/recon.py`; tolerances: betas/alphas 0.001, weights 0.005, BL posterior 1e-4).
- Record any parameter choice in `docs/decisions.md` *before* looking at results.

## Git
- Conventional commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`). Never commit `data/`, `.env`, `live/snapshots/`, `research/private/`, `config/coverage.yaml`, generated workbooks or vendor data.
- Code repo is public: assume everything committed is seen by recruiters.
