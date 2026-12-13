"""Ask (r178): the partner's assistant, answering from the partner's own counter, lab or clinic data.

The common questions are answered exactly, from the same numbers the pages show, with at most one suggested
action that the person taps to do themselves; nothing is ordered, sent or changed by the assistant. Anything
else goes to the existing AI reader with a snapshot of this partner's own numbers. Money is only in the owner's
answers. Patients are never looked up or summarised here.
"""
from __future__ import annotations

import json
import math
import re
import time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .fieldcrypt import blind
from .db import get_db
from .models import ClinicFollow, CounterBill, LabVisit, PartnerUser, Store, Token
from .partner import PASK_SYSTEM, _snapshot, me

r = APIRouter(prefix="/api/partner")
MONEY = ("owner", "manager")

SUGGEST = {"pharmacy": ["What should I reorder?", "What expires this month?", "Any discounts above 10% today?", "How were sales yesterday?"],
           "lab": ["Which samples are still waiting?", "Any results to look at again?", "Which reports are due by noon?"],
           "hospital": ["Who hasn’t booked their follow-up?", "How long is the wait for each doctor?", "Who missed a follow-up last week?"]}


class AskIn(BaseModel):
    q: str


@r.get("/ask/suggest")
def suggest(db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    s = db.get(Store, u.store_id)
    out = list(SUGGEST.get(s.kind if s else "", []))
    if u.role not in MONEY:
        out = [x for x in out if "sales" not in x.lower() and "discount" not in x.lower()]
    return {"suggest": out}


def _ans(text: str, items: list | None = None, action: dict | None = None, ai: bool = False) -> dict:
    return {"answer": text, "items": items or [], "action": action, "ai": ai}


# ------------------------------------------------------------------------------------------------ medical shop
def _shop(db: Session, s: Store, u: PartnerUser, q: str) -> dict | None:
    from .desk import _days_left, _stock_rows, _velocity
    if re.search(r"reorder|re-order|run(ning)? out|order (this|next)|what.*(buy|order)|stock up", q):
        rows = _stock_rows(db, s)
        need = []
        for x in rows:
            pd = x["perDay"]
            cover = (x["qty"] / pd) if pd else (0 if x["qty"] <= 0 else 999)
            if x["status"] in ("out", "low") or cover < 7:
                want = max(int(math.ceil(pd * 21)) - x["qty"], x["reorder"] * 2 - x["qty"], 10 if x["qty"] <= 0 else 0)
                if want > 0:
                    need.append((cover, x, want))
        if not need:
            return _ans("Nothing runs short this week, going by the last 30 days of bills.")
        need.sort(key=lambda t: t[0])
        sup = need[0][1]["supplier"]
        items = [{"title": x["name"], "sub": ("out of stock" if x["qty"] <= 0 else f"{x['qty']} left" + (f", about {x['perDay']:g} a day" if x["perDay"] else "")),
                  "right": f"order {w}", "sku": x["sku"], "qty": w, "supplier": x["supplier"]} for _, x, w in need[:8]]
        day = (date.today() + timedelta(days=max(1, int(need[0][0])))).strftime("%A") if need[0][0] < 7 else "next week"
        return _ans(f"From the last 30 days of bills, {len(need)} medicine{'s' if len(need) != 1 else ''} run{'s' if len(need) == 1 else ''} short before {day}:", items,
                    {"kind": "po", "label": "Add to my order list", "note": "Nothing is sent to a supplier until you send it from Purchases.",
                     "lines": [{"sku": i["sku"], "name": i["title"], "qty": i["qty"], "supplier": i["supplier"] or sup} for i in items]})
    if re.search(r"expir|expiry|out of date", q):
        rows = [x for x in _stock_rows(db, s) if x["batches"] and _days_left(x["batches"][0]["exp"]) <= 60]
        if not rows:
            return _ans("Nothing on the shelf expires in the next 60 days.")
        rows.sort(key=lambda x: x["batches"][0]["days"])
        items = [{"title": x["name"], "sub": f"Batch {x['batches'][0]['batch'] or '—'} · {x['batches'][0]['qty']} strips", "right": f"{x['batches'][0]['days']} days"} for x in rows[:8]]
        return _ans(f"{len(rows)} medicine{'s' if len(rows) != 1 else ''} expire within 60 days. Sell these first, or return them while the supplier still takes them:", items,
                    {"kind": "view", "view": "dstock", "label": "Open Stock"})
    if re.search(r"discount", q):
        if u.role not in MONEY:
            return _ans("Discount figures are for the owner.")
        t0 = datetime.combine(date.today(), datetime.min.time()).timestamp()
        bills = db.scalars(select(CounterBill).where(CounterBill.store_id == s.id, CounterBill.t >= t0, CounterBill.cancelled.is_(False))).all()
        big = [b for b in bills if b.mrp_total and b.discount / b.mrp_total * 100 > 10.01]
        by: dict[str, int] = {}
        for b in bills:
            if b.discount:
                by[b.by] = by.get(b.by, 0) + 1
        names = {p.id: p.name for p in db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id)).all()}
        most = max(by.items(), key=lambda kv: kv[1]) if by else None
        head = f"{len(big)} bill{'s' if len(big) != 1 else ''} above 10% today." if big else "None above 10% today."
        tail = f" {names.get(most[0], 'Someone')} gave a discount on {most[1]} bill{'s' if most[1] != 1 else ''}, the most at the counter." if most else ""
        return _ans(head + tail)
    if re.search(r"sales|sold|takings|revenue|how (was|were) (today|yesterday)", q):
        if u.role not in MONEY:
            return _ans("Sales figures are for the owner.")
        t0 = datetime.combine(date.today(), datetime.min.time()).timestamp()
        y = "yesterday" in q
        a = t0 - 86400 if y else t0
        bills = db.scalars(select(CounterBill).where(CounterBill.store_id == s.id, CounterBill.t >= a, CounterBill.t < a + 86400, CounterBill.cancelled.is_(False))).all()
        top: dict[str, int] = {}
        for b in bills:
            for ln in b.lines or []:
                top[ln["name"]] = top.get(ln["name"], 0) + int(ln["qty"])
        best = ", ".join(f"{n} ({q_})" for n, q_ in sorted(top.items(), key=lambda kv: -kv[1])[:3])
        return _ans(f"{'Yesterday' if y else 'Today so far'}: ₹{sum(b.total for b in bills):,} across {len(bills)} counter bill{'s' if len(bills) != 1 else ''}." + (f" Most sold: {best}." if best else ""))
    return None


# ------------------------------------------------------------------------------------------------ lab
def _lab(db: Session, s: Store, u: PartnerUser, q: str) -> dict | None:
    from .labdesk import DEFAULTS, _qc_state, analytes_of
    open_ = db.scalars(select(LabVisit).where(LabVisit.store_id == s.id, LabVisit.status != "signed").order_by(LabVisit.t)).all()
    if re.search(r"waiting|pending|still|left|not done", q):
        if not open_:
            return _ans("Nothing is waiting. Every sample has a signed report.")
        st = _qc_state(db, s.id)
        held = [v for v in open_ if any(st.get(a, {}).get("state") == "reject" for t in v.tests for a in analytes_of(t["code"]))]
        reg = [v for v in open_ if v.status == "registered"]
        res = [v for v in open_ if v.status == "resulted"]
        parts = [f"{len(open_)} sample{'s' if len(open_) != 1 else ''} without a signed report."]
        if reg:
            parts.append(f"{len(reg)} not collected yet.")
        if held:
            parts.append(f"{len(held)} held for a control rerun.")
        if res:
            parts.append(f"{len(res)} ready to check and sign.")
        items = [{"title": (v.patient or {}).get("name", "Patient"), "sub": ", ".join(t["name"] for t in v.tests[:3]), "right": {"registered": "not collected", "collected": "on the analyser", "resulted": "ready to sign"}.get(v.status, v.status)} for v in open_[:8]]
        return _ans(" ".join(parts), items, {"kind": "view", "view": "lresults", "label": "Open Results"})
    if re.search(r"odd|again|wrong|mix|strange|unusual|second look|check", q):
        flagged = []
        for v in open_:
            if not v.phone or not v.results:
                continue
            prev = db.scalars(select(LabVisit).where(LabVisit.store_id == s.id, LabVisit.phone_ix == blind(v.phone), LabVisit.status == "signed",
                                                     LabVisit.id != v.id).order_by(LabVisit.t.desc()).limit(5)).all()
            last = {}
            for pv in prev:
                for a, x in (pv.results or {}).items():
                    last.setdefault(a, x.get("v"))
            for a, x in v.results.items():
                lv, nv = last.get(a), x.get("v")
                if lv and nv and (nv / lv >= 2.5 or lv / nv >= 2.5):
                    flagged.append({"title": (v.patient or {}).get("name", "Patient"), "sub": f"{DEFAULTS.get(a, (a,))[0]} {nv:g} now, {lv:g} last time", "right": "check", "visit": v.id})
        if not flagged:
            return _ans("Nothing looks out of line against these patients’ last reports here.")
        return _ans(f"{len(flagged)} result{'s' if len(flagged) != 1 else ''} changed a lot since the last report here. A jump like this is often a sample mix-up, so it is worth a rerun before you sign:",
                    flagged[:6], {"kind": "hold", "visits": list(dict.fromkeys(f["visit"] for f in flagged))[:6], "label": "Hold and rerun" if len(flagged) == 1 else f"Hold {len({f['visit'] for f in flagged})} and rerun",
                                  "note": "Nothing is sent to the patient until you release it."})
    if re.search(r"due|noon|late|overdue|today", q):
        from .models import LabTest
        tat = {t.code: t.tat_hours for t in db.scalars(select(LabTest).where(LabTest.store_id == s.id)).all()}
        due = []
        for v in open_:
            h = max([tat.get(t["code"], 24) for t in v.tests] or [24])
            at = (v.collected_at or v.t) + h * 3600
            due.append((at, v))
        due.sort(key=lambda x: x[0])
        if not due:
            return _ans("No reports are due.")
        items = [{"title": (v.patient or {}).get("name", "Patient"), "sub": ", ".join(t["name"] for t in v.tests[:3]),
                  "right": ("overdue" if at < time.time() else datetime.fromtimestamp(at).strftime("%-I:%M %p"))} for at, v in due[:8]]
        late = sum(1 for at, _ in due if at < time.time())
        return _ans(f"{len(due)} report{'s' if len(due) != 1 else ''} to finish" + (f", {late} already past the time you promised." if late else "."), items,
                    {"kind": "view", "view": "lresults", "label": "Open Results"})
    return None


# ------------------------------------------------------------------------------------------------ clinic
def _clinic(db: Session, s: Store, u: PartnerUser, q: str) -> dict | None:
    from .clinicdesk import _booked, _docs
    from .queue import pace, today as qday
    if re.search(r"follow|book|missed|came back|reminder", q):
        d0 = date.today()
        last = "missed" in q or "last week" in q
        rows = db.scalars(select(ClinicFollow).where(ClinicFollow.store_id == s.id, ClinicFollow.closed == "",
                                                     ClinicFollow.due >= (d0 - timedelta(days=7)).isoformat(),
                                                     ClinicFollow.due <= (d0 if last else d0 + timedelta(days=7)).isoformat())).all()
        if u.role == "doctor":
            rows = [f for f in rows if f.doctor_id == u.id]
        rows = [f for f in rows if not _booked(db, f) and (f.due < d0.isoformat() if last else True)]
        if not rows:
            return _ans("Everyone due has booked." if not last else "Nobody missed a follow-up last week.")
        docs = _docs(db, s.id)
        items = [{"title": f.name, "sub": (f.reason or "Follow-up") + (f" · Dr {docs[f.doctor_id]}" if f.doctor_id in docs else ""),
                  "right": date.fromisoformat(f.due).strftime("%a %-d %b")} for f in sorted(rows, key=lambda f: f.due)[:8]]
        return _ans(f"{len(rows)} patient{'s' if len(rows) != 1 else ''} {'missed their follow-up' if last else 'still to book'}:", items,
                    {"kind": "view", "view": "today", "label": "Open follow-ups"})
    if re.search(r"wait|queue|how long", q):
        day = qday()
        docs = db.scalars(select(PartnerUser).where(PartnerUser.store_id == s.id, PartnerUser.role == "doctor", PartnerUser.active.is_(True))).all()
        items = []
        for d in docs:
            n = len(db.scalars(select(Token.id).where(Token.store_id == s.id, Token.doctor_id == d.id, Token.day == day, Token.state == "waiting")).all())
            p = pace(db, s.id, d.id, day)
            items.append({"title": f"Dr {d.name}", "sub": f"{n} waiting" + (f" · about {p} min each" if p else ""), "right": (f"~{n * p} min" if p and n else "no wait" if not n else "pace not known yet")})
        if not items:
            return _ans("No doctors are set up at this clinic yet.")
        return _ans("Right now:", items, {"kind": "view", "view": "queue", "label": "Open OP queue"})
    return None


@r.post("/ask2")
def ask(body: AskIn, db: Session = Depends(get_db, scope="function"), u: PartnerUser = Depends(me)):
    q = (body.q or "").strip()[:300]
    if len(q) < 2:
        raise HTTPException(400, "Type a question.")
    s = db.get(Store, u.store_id)
    ql = q.lower()
    fn = {"pharmacy": _shop, "lab": _lab, "hospital": _clinic}.get(s.kind)
    if fn:
        try:
            out = fn(db, s, u, ql)
        except Exception as e:  # noqa: BLE001 — a broken rule falls back to the general answer, never to an error page
            print(f"[ask2] rule failed: {type(e).__name__}: {str(e)[:160]}", flush=True)
            out = None
        if out:
            return out
    snap = _snapshot(db, s)
    if u.role not in MONEY:
        snap["last7days"].pop("revenue", None)
    from . import ai as AI
    if AI.available():
        try:
            r2 = AI.create(max_tokens=300, system=PASK_SYSTEM.format(kind=s.kind) + (" Do not mention money; this person is not the owner." if u.role not in MONEY else ""),
                           messages=[{"role": "user", "content": f"Numbers:\n{json.dumps(snap)[:8000]}\n\nQuestion: {q}"}])
            text = "".join(b.text for b in r2.content if getattr(b, "type", "text") == "text").strip()
            if text:
                return _ans(text[:900], ai=True)
        except Exception as e:  # noqa: BLE001
            print(f"[ask2] {type(e).__name__}: {str(e)[:160]}", flush=True)
    w = snap["last7days"]
    return _ans(f"In the last 7 days: {w['orders']} app orders, {w['completed']} completed." + (f" ₹{w['revenue']:,} in sales." if "revenue" in w else "") +
                " Try one of the suggestions below for your counter’s own numbers.")
