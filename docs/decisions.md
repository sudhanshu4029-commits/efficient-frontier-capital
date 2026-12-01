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
