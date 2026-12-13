"""The family's server-side inbox: notices (order status, report ready, visit confirmed, new message), appointment
requests at partner hospitals, and messages with partner stores. Everything here is a Postgres row; the app polls
/inbox and merges it into its notification centre, Lab results and Appointments."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import push as PUSH
from .auth import limit
from .db import get_db
from .models import Appointment, Household, Message, Notice, PushSub, Store, StoredFile, now
from .routes import household

r = APIRouter(prefix="/api/v1")


CATEGORY = {"order": "orders", "lab": "orders", "report": "reports", "prescription": "reports", "consult": "reports", "eye": "reports",
            "family": "family", "sharing": "family", "sos": "safety", "blood": "safety", "insight": "insights", "reminder": "meds"}
ALWAYS = {"safety"}       # emergencies are never muted


# Lock-screen privacy (DPDP requirements, "notifications hide health detail by default"): anyone near a phone can read
# its lock screen, so a push carries no medicine, clinic or test names unless the person turns details on. Results and
# the names of health problems never go on the lock screen. SOS and security alerts are always shown in full.
LOCK_DEFAULT = {"details": False, "token": True, "delivery": True}
_LOCK_SAY = {
    "en": {"meds": ("A reminder is due now", "Unlock to see the details"), "results": ("Something new in your Lab", "Open Urban Health to see it"),
           "other": ("You have an update", "Open Urban Health to see it")},
    "ta": {"meds": ("இப்போது ஒரு நினைவூட்டல் உள்ளது", "விவரங்களைப் பார்க்க திறக்கவும்"), "results": ("உங்கள் ஆய்வகப் பகுதியில் புதியது ஒன்று", "பார்க்க Urban Health-ஐத் திறக்கவும்"),
           "other": ("உங்களுக்கு ஒரு புதுப்பிப்பு உள்ளது", "பார்க்க Urban Health-ஐத் திறக்கவும்")},
    "te": {"meds": ("ఇప్పుడు ఒక రిమైండర్ ఉంది", "వివరాలు చూడటానికి అన్‌లాక్ చేయండి"), "results": ("మీ ల్యాబ్‌లో కొత్తది ఒకటి వచ్చింది", "చూడటానికి Urban Health తెరవండి"),
           "other": ("మీకు ఒక అప్‌డేట్ ఉంది", "చూడటానికి Urban Health తెరవండి")},
    "hi": {"meds": ("अभी एक रिमाइंडर है", "विवरण देखने के लिए अनलॉक करें"), "results": ("आपकी लैब में कुछ नया है", "देखने के लिए Urban Health खोलें"),
           "other": ("आपके लिए एक अपडेट है", "देखने के लिए Urban Health खोलें")},
}
RESULT_KINDS = {"lab_result", "report", "prescription", "consult", "eye"}
OPEN_KINDS = {"sos", "blood", "security"}


def lock_of(db: Session, user_id: str) -> dict:
    from .models import NoticePref
    pr = db.get(NoticePref, user_id) if user_id else None
    got = ((pr.prefs if pr else {}) or {}).get("lock") or {}
    return {k: bool(got.get(k, v)) for k, v in LOCK_DEFAULT.items()}


def lock_cat(kind: str, title: str = "") -> str:
    if kind in OPEN_KINDS:
        return "open"
    if kind in RESULT_KINDS:
        return "results"
    if kind in ("reminder", "meds", "refill", "dose"):
        return "meds"
    if "token" in (title or "").lower():
        return "token"
    if kind in ("order", "lab"):
        return "delivery"
    return "other"


def for_lock(data: dict, cat: str, lock: dict, lang: str = "en") -> dict:
    """The payload as it may appear on a locked phone."""
    if cat == "open":
        return data
    say = _LOCK_SAY.get(lang) or _LOCK_SAY["en"]
    out = dict(data)
    if cat == "results":
        out["title"], out["body"] = say["results"]
        return out
    if lock.get("details"):
        return data
    if cat == "token" and lock.get("token"):
        out["body"] = ""            # the token number and place in the queue, never the clinic
        return out
    if cat == "delivery" and lock.get("delivery"):
        out["body"] = ""            # minutes away, never the item names
        return out
    out["title"], out["body"] = say["meds"] if cat == "meds" else say["other"]
    return out


def send_private(db: Session, s, data: dict, cat: str, lang: str = "en"):
    return PUSH.send(s.sub, for_lock(data, cat, lock_of(db, s.user_id), lang))


def audience(db: Session, household_id: str, member_id: str = "", to_user: str = "") -> set[str] | None:
    """Accounts allowed to hear about this notice. None means the old household-wide behaviour.
    A notice about a per-person member goes only to those who may read that person's reports."""
    if to_user:
        return {to_user}
    if not member_id:
        return None
    from .models import Person, User
    p = db.get(Person, member_id)
    if not p:
        return None
    from .people import access
    return {u.id for u in db.scalars(select(User).where(User.household_id == household_id)) if access(db, u, p).can("summary")}


def wants_push(db: Session, user_id: str, kind: str) -> bool:
    from .models import NoticePref
    cat = CATEGORY.get(kind, "other")
    if cat in ALWAYS:
        return True
    pr = db.get(NoticePref, user_id)
    if not pr:
        return True
    prefs = pr.prefs or {}
    if prefs.get(cat, True) is False:
        return False
    # quiet hours ("22:00-07:00", IST): everything waits in the inbox except emergencies and the dose times people set
    q = str(prefs.get("quiet") or "")
    if q and kind != "reminder" and cat != "meds":
        try:
            import datetime as _d
            from zoneinfo import ZoneInfo
            a, b = q.split("-")
            n = _d.datetime.now(ZoneInfo("Asia/Kolkata"))
            m = n.hour * 60 + n.minute
            s0, s1 = (int(a[:2]) * 60 + int(a[3:5])), (int(b[:2]) * 60 + int(b[3:5]))
            if (s0 <= m < s1) if s0 < s1 else (m >= s0 or m < s1):
                return False
        except Exception:
            pass
    return True


WA_BY_CAT = {"reports": "WA_TEMPLATE_REPORT", "orders": "WA_TEMPLATE_ORDER"}


def wa_wanted(db: Session, user_id: str) -> bool:
    """Only people who turned on WhatsApp updates (at sign-in or in Settings) are messaged there."""
    from .models import NoticePref
    pr = db.get(NoticePref, user_id)
    return bool(pr and (pr.prefs or {}).get("wa") is True)


def wa_notify(db: Session, household_id: str, kind: str, title: str, member_id: str = "", who: set | None = None,
              wa: tuple | None = None) -> int:
    """An update on WhatsApp, for accounts that opted in, with an approved template.

    `wa` is (template setting, [values]) written for WhatsApp by the caller; "{whose}" in a value becomes "your" or
    "Amma's" for each reader. Without it, reports and orders use their own short lines, and every other kind is not
    sent, because its title may name a clinic, a doctor or a test. Nothing sent here names a test, medicine or
    result (anyone may see a phone's screen). wa=() turns WhatsApp off for one notice."""
    from . import whatsapp as WA
    params = None
    if wa is not None:
        if not wa:
            return 0
        env, params = wa[0], list(wa[1])
    elif kind in RESULT_KINDS or CATEGORY.get(kind) == "reports":
        env = "WA_TEMPLATE_REPORT"
    elif CATEGORY.get(kind) == "orders":
        env = "WA_TEMPLATE_ORDER"
    else:
        return 0
    if not household_id or not WA.template_ready(env):
        return 0
    from .models import Person, User
    p = db.get(Person, member_id) if member_id else None
    first = ((p.name if p else "") or "").split(" ")[0]
    n = 0
    for u in db.scalars(select(User).where(User.household_id == household_id, User.phone_verified == True)).all():  # noqa: E712
        if who is not None and u.id not in who:
            continue
        if not (u.phone and wa_wanted(db, u.id) and wants_push(db, u.id, kind)):
            continue
        own = not member_id or u.member_id == member_id or (p is not None and p.owner_user == u.id)
        whose = "your" if own or not first else f"{first}'s"
        if params is not None:
            ps = [str(x).replace("{whose}", whose) for x in params]
        elif env == "WA_TEMPLATE_REPORT":
            ps = [whose]
        else:
            # a lab reminder's title names the test ("HbA1c is due"), so WhatsApp gets a neutral line instead
            ps = ["A recheck is due soon" if kind == "lab" else re.sub(r"\s+", " ", title or "Your order was updated").strip()[:60]]
        n += 1 if WA.send_template(u.phone, env, ps) else 0
    return n


def notify(db: Session, household_id: str, kind: str, title: str, body: str = "", ref: dict | None = None, member_id: str = "", url: str = "/app", to_user: str = "",
           wa: tuple | None = None) -> Notice:
    """One notice row + a push to the phones allowed to see it (when push is configured)."""
    try:
        from .phase5 import paused_kinds
        if kind in paused_kinds(db):   # an admin paused this message everywhere (Content → Messages)
            return Notice(household_id=household_id, kind=kind, title=title[:160])
    except Exception:
        pass
    n = Notice(household_id=household_id, member_id=member_id or "", kind=kind, title=title[:160], body=body[:400], ref=ref or {}, to_user=to_user or "")
    db.add(n)
    who = audience(db, household_id, member_id or "", to_user or "")
    try:
        wa_notify(db, household_id, kind, title, member_id, who, wa)
    except Exception as e:
        print("[inbox] whatsapp failed:", str(e)[:120], flush=True)
    if PUSH.ready():
        subs = db.scalars(select(PushSub).where(PushSub.household_id == household_id)).all() if who is None else \
            db.scalars(select(PushSub).where(PushSub.user_id.in_(list(who) or [""]))).all()
        for s in subs:
            if s.user_id and not wants_push(db, s.user_id, kind):
                continue
            try:
                from .notice_i18n import tr, user_lang
                lang = user_lang(db, s.user_id)       # each phone gets the push in its owner's language
                ok, status, _ = send_private(db, s, {"title": tr(title, lang)[:80], "body": tr(body, lang)[:160], "url": url,
                                                     # one notification per order that updates in place, like delivery apps
                                                     "tag": ("o-" + str((ref or {}).get("order"))) if (ref or {}).get("order") else kind},
                                             lock_cat(kind, title), lang)
                if not ok and status in (404, 410):
                    db.delete(s)
            except Exception:
                pass
    return n


def notice_json(n: Notice) -> dict:
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "ref": n.ref or {}, "t": n.t, "read": n.read, "member": n.member_id}


@r.get("/inbox")
def inbox(request: Request, since: int = 0, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    if not h:
        return {"notices": [], "appointments": [], "unreadMessages": 0, "t": now()}
    from .auth import current_user
    u = current_user(request, db)
    rows = [n for n in db.scalars(select(Notice).where(Notice.household_id == h.id, Notice.t > since).order_by(Notice.t.desc(), Notice.id.desc()).limit(100)).all()
            if (who := audience(db, h.id, n.member_id, n.to_user)) is None or (u is not None and u.id in who)]
    ap = _visible(db, u, db.scalars(select(Appointment).where(Appointment.household_id == h.id).order_by(Appointment.created.desc()).limit(60)).all())
    unread = db.scalar(select(func.count(Message.id)).where(Message.household_id == h.id, Message.sender == "partner", Message.read_family == False)) or 0  # noqa: E712
    from .notice_i18n import tr
    lang = (u.lang if u is not None else "") or "en"
    return {"notices": [notice_json(n) | {"title": tr(n.title, lang), "body": tr(n.body, lang)} for n in rows], "appointments": [appt_json(db, a) for a in ap], "unreadMessages": unread, "t": now()}


class ReadIn(BaseModel):
    ids: list[int] = []


@r.post("/inbox/read")
def inbox_read(body: ReadIn, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    if not h:
        return {"ok": True}
    for n in db.scalars(select(Notice).where(Notice.household_id == h.id, Notice.id.in_(body.ids[:200]))).all():
        n.read = True
    return {"ok": True}


# ---- appointments at partner hospitals / clinics ---------------------------------------------------------------------------
def appt_json(db: Session, a: Appointment) -> dict:
    s = db.get(Store, a.store_id)
    return {"id": a.id, "store": {"id": s.id, "name": s.name, "phone": s.phone, "address": ", ".join(x for x in (s.address, s.area, s.city) if x), "lat": s.lat, "lng": s.lng} if s else None,
            "member": a.member_id, "memberName": a.member_name, "kind": a.kind, "date": a.date, "time": a.time, "why": a.why, "doctor": a.doctor,
            "status": a.status, "slotDate": a.slot_date, "slotTime": a.slot_time, "note": a.note, "created": a.created, "updated": a.updated,
            "live": bool(a.call_started and not a.call_ended), "hasRx": bool(a.rx), "hasSummary": bool(a.summary), **_op_extra(db, a)}


def _op_extra(db: Session, a: Appointment) -> dict:
    from .opbook import json_extra
    return json_extra(db, a)


class ApptIn(BaseModel):
    store: str
    member: str = ""
    memberName: str = ""
    kind: str = "visit"
    date: str
    time: str = ""
    why: str = ""
    doctor: str = ""
    doctorId: str = ""
    payNow: bool = False
    priority: str = ""


@r.post("/appointments")
def appt_request(body: ApptIn, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key)
    if not h:
        raise HTTPException(400, "missing household key")
    limit(request, f"appt:{h.id}", 20, 3600)
    s = db.get(Store, body.store)
    if not s or not s.active or s.kind != "hospital":
        raise HTTPException(404, "This hospital is not a partner yet. Call them, then add the visit to your appointments.")
    if len(body.date) != 10:
        raise HTTPException(400, "choose a date")
    from . import opbook
    d = opbook.doctor_for(db, s, body.doctorId or body.doctor)
    if d and body.time and opbook.op_cfg(s).get("instant", True) and opbook.grid(s, d, body.date):
        # A real slot from the doctor's timings: booked at once, no waiting for the desk to confirm.
        a = opbook.book(db, h, s, d, body.date, body.time, body.member, body.memberName, body.why, body.kind, body.payNow, body.priority)
        try:
            from .partner import alert_store
            alert_store(db, s.id, f"New booking · {body.memberName or 'a patient'} · {body.date} {body.time}",
                        f"{body.memberName or 'A patient'} booked {d.name} on {body.date} at {body.time}.\nReason: {body.why or '—'}\nPass code: {a.pass_code}")
        except Exception as e:
            print("[appts] store alert failed:", str(e)[:120], flush=True)
        return appt_json(db, a)
    a = Appointment(household_id=h.id, member_id=body.member[:32], member_name=body.memberName[:80], store_id=s.id, kind="video" if body.kind == "video" else "visit",
                    date=body.date, time=body.time[:8], why=body.why[:160], doctor=body.doctor[:80])
    db.add(a)
    db.flush()
    try:
        from .partner import alert_store
        alert_store(db, s.id, f"Visit request · {body.memberName or 'a family member'} · {body.date}",
                    f"{body.memberName or 'A family member'} asked for a {'video' if body.kind == 'video' else 'in-person'} visit on {body.date} {body.time or ''}{' with ' + body.doctor if body.doctor else ''}.\nReason: {body.why or '—'}\nConfirm a slot or offer another time in the portal; the family is notified at once.")
    except Exception as e:
        print("[appts] store alert failed:", str(e)[:120], flush=True)
    return appt_json(db, a)


def _visible(db: Session, u, rows: list) -> list:
    """A hospital visit booked for a person is health information about them: like a lab booking, only the people who
    may read that person's records see it (the household key alone is not enough). Visits for the old household-blob
    members keep the household-wide behaviour (people.order_allowed)."""
    from .people import order_allowed
    return [a for a in rows if order_allowed(db, u, a.member_id)]


@r.get("/appointments")
def appt_list(request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    if not h:
        return {"appointments": []}
    from .auth import current_user
    rows = db.scalars(select(Appointment).where(Appointment.household_id == h.id).order_by(Appointment.created.desc()).limit(100)).all()
    return {"appointments": [appt_json(db, a) for a in _visible(db, current_user(request, db), rows)]}


@r.post("/appointments/{aid}/cancel")
def appt_cancel(aid: str, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    a = db.get(Appointment, aid)
    if not h or not a or a.household_id != h.id:
        raise HTTPException(404)
    if a.status in ("done", "cancelled", "declined", "missed"):
        raise HTTPException(400, "This visit is already closed.")
    from .opbook import cancel
    cancel(db, a)
    return appt_json(db, a)


# ---- messages with a partner store ----------------------------------------------------------------------------------------
def msg_json(m: Message) -> dict:
    return {"id": m.id, "sender": m.sender, "name": m.sender_name, "text": m.text, "fileId": m.file_id, "t": m.t}


@r.get("/messages/threads")
def threads(db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    if not h:
        return {"threads": []}
    rows = db.scalars(select(Message).where(Message.household_id == h.id).order_by(Message.t.desc()).limit(500)).all()
    seen, out = {}, []
    for m in rows:
        if m.store_id in seen:
            if m.sender == "partner" and not m.read_family:
                seen[m.store_id]["unread"] += 1
            continue
        s = db.get(Store, m.store_id)
        seen[m.store_id] = {"store": {"id": m.store_id, "name": s.name if s else "Partner", "kind": s.kind if s else ""}, "last": msg_json(m), "unread": 1 if (m.sender == "partner" and not m.read_family) else 0}
        out.append(seen[m.store_id])
    return {"threads": out}


@r.get("/messages")
def messages(store: str, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key, create=False)
    if not h:
        return {"messages": []}
    rows = db.scalars(select(Message).where(Message.household_id == h.id, Message.store_id == store).order_by(Message.t.asc()).limit(300)).all()
    for m in rows:
        if m.sender == "partner":
            m.read_family = True
    s = db.get(Store, store)
    return {"store": {"id": store, "name": s.name if s else "Partner", "kind": s.kind if s else "", "phone": s.phone if s else ""}, "messages": [msg_json(m) for m in rows]}


class MsgIn(BaseModel):
    store: str
    text: str = ""
    fileId: str = ""
    name: str = ""


@r.post("/messages")
def send_message(body: MsgIn, request: Request, db: Session = Depends(get_db, scope="function"), x_dokko_key: str | None = Header(None)):
    h = household(db, x_dokko_key)
    if not h:
        raise HTTPException(400, "missing household key")
    limit(request, f"msg:{h.id}", 120, 3600)
    s = db.get(Store, body.store)
    if not s or not s.active:
        raise HTTPException(404, "partner not found")
    text, fid = body.text.strip()[:2000], body.fileId.strip()[:48]
    if not text and not fid:
        raise HTTPException(400, "Write a message or attach a document.")
    if fid and not db.get(StoredFile, (h.id, fid)):
        raise HTTPException(400, "That document has not synced yet; try again in a moment.")
    m = Message(household_id=h.id, store_id=s.id, sender="family", sender_name=body.name[:80], text=text, file_id=fid, read_family=True)
    db.add(m)
    db.flush()
    return msg_json(m)
