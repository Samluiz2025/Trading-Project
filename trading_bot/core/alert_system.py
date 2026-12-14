"""
alert_system.py – Telegram alerts with delivery guarantees.

* Every alert is first written to the database outbox with a dedup key, so
  the same signal/event is never sent twice – not after a restart, and not
  by a second process.
* Sending checks Telegram's answer, respects 429 rate limits and retries.
  Unsent alerts stay in the outbox and are retried on the next cycle.
* HTML formatting with escaping (the old Markdown messages could be
  rejected silently by Telegram).
"""
from __future__ import annotations

import html
import logging
import os
import time
from datetime import datetime, timezone
from typing import Optional

from .store import Store

logger = logging.getLogger(__name__)


def _creds() -> tuple[str, str]:
    token = os.getenv("TELEGRAM_VALID_BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat = os.getenv("TELEGRAM_VALID_CHAT_ID") or os.getenv("TELEGRAM_CHAT_ID", "")
    return token, chat


def telegram_enabled() -> bool:
    t, c = _creds()
    return bool(t and c)


def send_telegram(text: str, session=None, tries: int = 3) -> tuple[bool, Optional[str]]:
    token, chat = _creds()
    if not token or not chat:
        return False, "telegram not configured"
    import requests
    s = session or requests
    err = None
    for attempt in range(tries):
        try:
            r = s.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=10, json={
                "chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True})
            body = r.json() if r.content else {}
            if r.status_code == 200 and body.get("ok"):
                return True, None
            if r.status_code == 429:
                wait = int(body.get("parameters", {}).get("retry_after", 5))
                time.sleep(min(wait, 30))
                err = f"429 retry_after={wait}"
                continue
            err = f"{r.status_code}: {body.get('description', r.text[:200])}"
            if 400 <= r.status_code < 500:
                break                     # bad request – retrying will not help
        except Exception as e:
            err = str(e)
        time.sleep(1.5 * (attempt + 1))
    return False, err


def queue(store: Store, kind: str, text: str, payload: dict, symbol: str | None = None,
          dedup_key: str | None = None) -> Optional[int]:
    aid = store.add_alert(kind, text, payload, symbol=symbol, dedup_key=dedup_key)
    if aid is not None:
        logger.info("ALERT %s %s\n%s", kind, symbol or "", _plain(text))
    return aid


def flush(store: Store, max_age_minutes: int = 120) -> int:
    """Send queued alerts. Returns how many were delivered."""
    if not telegram_enabled():
        return 0
    sent = 0
    now = datetime.now(timezone.utc)
    for a in store.unsent_alerts():
        age = (now - datetime.fromisoformat(a["created_at"])).total_seconds() / 60
        if age > max_age_minutes and a["kind"] in ("SIGNAL",):
            store.mark_alert(a["id"], False, "expired before delivery")
            continue
        ok, err = send_telegram(a["text"])
        store.mark_alert(a["id"], ok, err)
        if ok:
            sent += 1
        else:
            logger.warning("Telegram delivery failed (%s): %s", a["kind"], err)
    return sent


def _plain(text: str) -> str:
    import re
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _e(x) -> str:
    return html.escape(str(x))


def _fmt_time(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%a %H:%M UTC")
    except Exception:
        return iso


_TIER_HEAD = {"A": "🅰 A-SETUP", "B": "🅱 B-SETUP", "T": "📈 TREND-SETUP", "WATCH": "👀 WATCH ONLY"}


def signal_text(sig: dict, sizing: dict | None, news: list[dict], news_status: str,
                tier: str = "A", evidence: str = "") -> str:
    icon = "🟢" if sig["bias"] == "BUY" else "🔴"
    lines = [
        f"<b>{_TIER_HEAD.get(tier, tier)}</b>" + (f" – <i>{_e(evidence)}</i>" if evidence else ""),
        f"{icon} <b>{_e(sig['symbol'])} {_e(sig['bias'])} {'MARKET' if sig.get('order') == 'market' else 'LIMIT'}</b>"
        f" · {_e(sig.get('model', ''))} · score {sig['score']}",
        f"Entry <code>{sig['entry']}</code> | SL <code>{sig['sl']}</code> | TP <code>{sig['tp']}</code> (1:{sig['rr']})",
    ]
    if sizing:
        lots = f" → ~{sizing['lots']} lots" if sizing.get("lots") else ""
        note = f" ({_e(sizing['note'])})" if sizing.get("note") else ""
        lines.append(f"Risk ${sizing['risk_amount']:,.0f}{lots}{note}")
    if sig.get("sweep_kind"):
        lines.append(f"Sweep: {_e(sig['sweep_kind'])} @ {sig['sweep_level']:.5g} · BOS {sig['bos_level']:.5g}")
    if sig.get("order") == "market":
        lines.append("Enter now at market" + (f" · close by {_fmt_time(sig['exit_by'])}" if sig.get("exit_by") else ""))
    else:
        lines.append(f"Valid until {_fmt_time(sig['expires_at'])}" + (f" · {_e(sig['session'])}" if sig.get("session") else ""))
    if news:
        ev = news[0]
        lines.append(f"⚠️ {_e(ev['event'])} ({_e(ev['currency'])}) {ev['minutes_from_now']:+d} min")
    elif news_status != "ok":
        lines.append("⚠️ news calendar unavailable – check before entering")
    lines.append(f"<i>id {sig['signal_id']}</i>")
    return "\n".join(lines)


_EVENT_TEXT = {
    "FILLED": ("📥", "order filled"),
    "R1": ("🔔", "+1R reached – consider moving SL to breakeven"),
    "R2": ("💰", "+2R reached – consider partial profit"),
    "BE_MOVED": ("🛡️", "stop moved to breakeven"),
    "WIN": ("✅", "TARGET HIT"),
    "LOSS": ("❌", "STOP HIT"),
    "BE": ("➖", "closed at breakeven"),
    "EXPIRED": ("⌛", "order expired unfilled – cancel it"),
    "MISSED": ("🏃", "target reached before fill – cancel the order"),
}


def event_text(trade: dict, ev: dict) -> str:
    icon, label = _EVENT_TEXT.get(ev["type"], ("📌", ev["type"]))
    extra = f" ({ev['r']:+.2f}R)" if "r" in ev else ""
    return (f"{icon} <b>{_e(trade['symbol'])} {_e(trade['bias'])}</b> – {_e(label)}{extra}\n"
            f"Entry <code>{trade['entry']}</code> | SL <code>{trade.get('sl_current', trade['sl'])}</code> | "
            f"TP <code>{trade['tp']}</code>\n<i>id {trade['signal_id']}</i>")
