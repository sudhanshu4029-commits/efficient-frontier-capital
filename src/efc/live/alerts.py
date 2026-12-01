"""Alerts. P1.5: log only; P4 adds Telegram behind `send`."""

import logging

log = logging.getLogger("efc.alerts")


def send(msg: str) -> None:
    log.warning("ALERT %s", msg)
