"""Messages to Sudhanshu's phone through a Telegram bot, and the model budget alert."""

import logging
import os
from datetime import datetime

from efc.llm import gateway

log = logging.getLogger("efc.notify")
BUDGET_SHARE = 0.80


def _post(url: str, data: dict) -> None:
    import httpx

    httpx.post(url, json=data, timeout=20).raise_for_status()


def notify(text: str) -> bool:
    """False if no bot is set up or the message did not go. Never raises: an alert that can't be
    delivered must not stop the job that sent it. The error is logged without the bot's URL."""
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    try:
        _post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            {"chat_id": chat, "text": text[:4000]},
        )
        return True
    except Exception as e:
        log.warning("telegram message not sent: %s", type(e).__name__)
        return False


def budget_alert(con, now: datetime) -> None:
    """One alert a day once this month's Claude tokens pass 80% of the budget in llm.yaml."""
    from efc.live import alerts
    from efc.llm.usage import month_tokens

    budget = gateway.settings()["monthly_token_budget"]
    used = month_tokens(con, now.year, now.month)
    if used < BUDGET_SHARE * budget:
        return
    sent = "select 1 from alerts where kind = 'budget' and as_of = ?"
    if con.execute(sent, [now.date()]).fetchall():
        return
    detail = f"{used:,} of {budget:,} Claude tokens used this month ({used / budget:.0%})"
    con.execute("insert into alerts values (?, '*', 'budget', ?, ?)", [now.date(), detail, now])
    alerts.send(f"BUDGET {detail}")
