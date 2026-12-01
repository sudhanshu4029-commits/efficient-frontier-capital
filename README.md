# Efficient Frontier Capital

> Educational project. Personal paper portfolio. Not investment advice.

A paper-traded Nifty 100 fund run like a real investment firm. I (the analyst) and AI research desks propose sourced views; CAPM, Black–Litterman and a constrained optimiser size them; deterministic risk limits can veto any trade. The project measures, honestly and after costs, whether human views and AI views add value over theory alone.

**People and AI propose, the math sizes, risk can veto.**

## Status
Planning complete (2 Dec 2026). Build starts with Phase P0. Theory-only fund (strategy B) goes live on paper at the 31 Dec 2026 close.

## Folder map
| Path | What's there |
|---|---|
| `CLAUDE.md` | Rules and conventions for Claude Code working in this repo |
| `docs/superpowers/specs/2026-12-02-efc-rebuild-design.md` | The design: why, scope, phases, decisions |
| `docs/superpowers/plans/2026-12-02-efc-build-plan.md` | Step-by-step build plan (P0–P1.5 in detail, P2–P6 roadmap) |
| `docs/archive/2026-11-original-plan/` | Original Nov 2026 blueprint, execution guide, tracker and diagrams (read-only reference) |
| `src/efc/`, `tests/`, `config/`, `excel/` | Created during the build |

## Limitations
_Filled in as the build goes._

- **Survivorship bias (temporary):** index membership currently runs in `current_only` mode, so backtests use today's Nifty 100 members for every past date. The point-in-time loader exists (`efc.data.membership`, from an index-changes file); filling the 2012–2026 changes from NSE index-review circulars is a P5 task that must finish before the ablation. The live record from 31 Dec 2026 is unaffected.
- **Market-cap weights** (for the equilibrium Π) use today's shares outstanding × historical prices, so past weights ignore buybacks, issues and free-float changes.
