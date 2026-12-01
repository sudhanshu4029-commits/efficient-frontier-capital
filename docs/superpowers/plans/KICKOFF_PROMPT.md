Build Efficient Frontier Capital, starting now. Planning is finished and approved; this thread only builds.

Where: my project folder C:\Users\sudha\efficient-frontier-capital on my Windows PC. Run the work there through a Remote Control session, so Claude Code uses my Claude Pro plan, my Docker Desktop and my existing `ollama` container.

Read first, in this order:
1. CLAUDE.md (the rules; follow them strictly)
2. docs/superpowers/specs/2026-12-02-efc-rebuild-design.md (approved design)
3. docs/superpowers/plans/2026-12-02-efc-build-plan.md (Part 1: Tasks 1–18, P0 → P1.5)
4. docs/superpowers/plans/2026-12-02-efc-build-plan-p2-p6.md (Part 2: Tasks 19–46), only when Part 1 is done

How:
- Execution method is Native: use superpowers:executing-plans and implement every task yourself, in order, test-first, one commit per task. No subagents. One fresh review of the whole branch at the end of each phase.
- Save tokens: follow CLAUDE.md's token rules, never load data files into context, and re-run only failing tests while fixing.
- Never touch docs/archive/ or recreate my ollama container.
- The protected date is the 31 Dec 2026 close: strategy B must be live (Task 18) with its first snapshot hash pushed. If anything threatens that, tell me early and cut from the "safe to postpone" list, never from "never cut".
- Ask me before creating the public GitHub repos (code repo and track-record repo): suggest names and I'll confirm. Ask before any paid data subscription.
- Keep me posted with a checklist per phase, and message me only for results, blockers or decisions.

Start with Task 1.
