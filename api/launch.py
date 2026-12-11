"""Urban Health is free for families. Always (11 Dec 2026).

The money comes from partners: labs, pharmacies, clinics and hospitals pay a monthly or yearly subscription for the
software they run their counter on, plus a small commission on the orders the app brings them (api/saas.py). Nothing in
the family app is sold.

The subscription machinery for families (plans, invoices, Razorpay, UPI) stays where it is, switched off behind one check:
`free_now()`. Every quota, gate and price surface reads it.

    FREE_UNTIL=always       (default: free for families, with no end date)
    FREE_UNTIL=2027-03-31   (a dated free period, the launch setting before 11 Dec 2026)
    FREE_UNTIL=             (empty: stored family plans apply again)

What "free" does not mean is unlimited AI. Reading a report with AI costs us money on every document, so each family has a
fair-use allowance (AI_FAIR_USE_MONTH, default 20 readings in 30 days). Past it the basic reader still reads the report and
nothing is lost; the AI reading comes back as the oldest one leaves the 30-day window.
"""
from __future__ import annotations

import os
import time
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
PLAN = "plus"                 # every feature, for every family
DEFAULT = "always"
ALWAYS = ("always", "forever", "yes", "on")


def _raw() -> str:
    return os.getenv("FREE_UNTIL", DEFAULT).strip()


def always() -> bool:
    """Free for families with no end date (the default)."""
    return _raw().lower() in ALWAYS


def until() -> date | None:
    """The last day of a dated free period, or None (free always, or paid plans apply)."""
    s = _raw()
    if not s or always():
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        print(f"[launch] FREE_UNTIL={s!r} is not 'always' or a YYYY-MM-DD date; family plans apply", flush=True)
        return None


def until_ts() -> int | None:
    """End of that day in IST, as a unix timestamp. None when free always."""
    d = until()
    if not d:
        return None
    return int(datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=IST).timestamp())


def free_now() -> bool:
    if always():
        return True
    ts = until_ts()
    return bool(ts and time.time() <= ts)


def label() -> str:
    """'31 March 2027' for a dated free period; empty when free always."""
    d = until()
    return d.strftime("%d %B %Y").lstrip("0") if d else ""


def free_words() -> str:
    """The sentence a family reads when they look for something to pay for."""
    if always():
        return "Urban Health is free for every family. There is nothing to pay for."
    return f"Every feature is free for your family until {label()}. There is nothing to pay for."


def fair_use() -> int:
    """AI readings a family can have in 30 days while it is free."""
    try:
        return max(1, int(os.getenv("AI_FAIR_USE_MONTH", "20")))
    except ValueError:
        return 20


def plan_of(h) -> str:
    """The plan a family's quotas should be read against: everything while it is free, else what they pay for."""
    return PLAN if free_now() else getattr(h, "plan", "free")


def state() -> dict:
    """What the app and the site need to say it: {free, always, until, label, fairUse}."""
    return {"free": free_now(), "always": always() and free_now(), "until": until_ts(), "label": label(), "fairUse": fair_use() if free_now() else None}
