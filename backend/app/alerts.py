"""Operational alerts: every incident is (1) logged, (2) stored in the `alerts` table so the
dashboard can show it, and (3) optionally POSTed to a Slack/Discord/Teams-style webhook.

Alerting must NEVER break the thing being alerted about, so every step is wrapped in try/except.
"""
from __future__ import annotations

import logging

import httpx

from .config import Settings
from .models import Alert

log = logging.getLogger("agentflow.alerts")
_LEVEL = {"info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}


def send_alert(session_factory, settings: Settings, level: str, title: str, detail: str = "",
               run_id: str | None = None) -> None:
    log.log(_LEVEL.get(level, logging.WARNING), "ALERT [%s] %s %s", level, title, detail[:300])
    try:
        with session_factory() as db:
            db.add(Alert(level=level, title=title[:200], detail=detail[:2000], run_id=run_id))
            db.commit()
    except Exception:  # pragma: no cover
        log.exception("could not store alert")
    if settings.alert_webhook_url:
        text = f"[AgentFlow {level.upper()}] {title}" + (f"\n{detail[:500]}" if detail else "")
        try:  # 'text' = Slack/Teams, 'content' = Discord
            httpx.post(settings.alert_webhook_url, json={"text": text, "content": text}, timeout=5)
        except Exception as e:
            log.warning("alert webhook failed: %s", e)
