"""Alerts: always logged, and sent to Telegram if a bot is set up."""

import logging

from efc.cio.notify import notify

log = logging.getLogger("efc.alerts")


muted = False  # rehearsals log their alerts but never send them


def send(msg: str) -> None:
    log.warning("ALERT %s", msg)
    if not muted:
        notify(msg)
