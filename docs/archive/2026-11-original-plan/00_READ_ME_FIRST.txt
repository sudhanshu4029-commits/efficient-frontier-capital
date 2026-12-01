EFFICIENT FRONTIER CAPITAL - PROJECT FOLDER  (working name; rename freely)
A multi-agent investment firm where AI analysts propose views and portfolio
theory decides the weights. Paper-traded on the Nifty 100.

WHAT'S INSIDE
01_Efficient_Frontier_Capital_Build_Blueprint.pdf   The full plan (7 pages): how it
        differs from existing AI hedge-fund projects, the theory core with every
        formula (SCL, CAPM/SML, four-factor, Black-Litterman, tangency, CAL/CML,
        y*, Sharpe, Treynor, Jensen, M2, IR), the ten-desk org chart, architecture,
        tech stack, Excel twin, event taxonomy and view schema, construction and
        risk limits, the A-E ablation, leakage traps, 12-week plan, reading list,
        risks, repo layout, resume bullets and interview questions.
02_Efficient_Frontier_Capital_Free_Build_Options.pdf   Building it for free (1 page).
diagrams/   The nine diagrams as images, ready for your README or slides.

THE PRINCIPLE
AI proposes, the math decides, risk can veto. LLM desks only produce sourced,
time-stamped views with a confidence level. Black-Litterman blends them into
CAPM equilibrium returns; a constrained optimiser sets weights; deterministic
risk limits can block any trade.

THE KEY EXPERIMENT
Theory only vs theory + AI views, after costs, with a four-factor check on any
alpha. Treat the live paper portfolio from December 2026 as the real evidence:
an LLM may already "know" how 2023-26 turned out.

RULES
- Personal paper portfolio only. No public stock recommendations (advice and
  research for others need SEBI registration). Mark everything "not investment advice".
- Store extracted fields and short quotes from filings and news, not full articles.

START HERE
Download the IIMA factor file and five years of monthly prices for ten Nifty
stocks. Compute each stock's beta from the SCL in Python and in Excel. When they
agree to three decimals, the theory core has begun.
