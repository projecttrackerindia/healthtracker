"""A plain clash check before a doctor signs (r178): the same medicine twice, a few well-known dangerous pairs, and the
allergies and current medicines the family shared for this visit. It warns; it never blocks. The doctor decides.

The pair list is deliberately short and conservative: it is a second pair of eyes for the commonest serious clashes in
Indian OPD prescribing, not a drug-interaction database, and the screen says so.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import CatalogMed

# brand stems we see often → salt, for when the catalogue doesn't know the brand
BRANDS = {"glycomet": "metformin", "telma": "telmisartan", "atorva": "atorvastatin", "rosuvas": "rosuvastatin", "ecosprin": "aspirin",
          "clopilet": "clopidogrel", "dolo": "paracetamol", "crocin": "paracetamol", "pan": "pantoprazole", "pantocid": "pantoprazole",
          "omez": "omeprazole", "azithral": "azithromycin", "azee": "azithromycin", "augmentin": "amoxicillin clavulanate", "mox": "amoxicillin",
          "taxim": "cefixime", "zifi": "cefixime", "brufen": "ibuprofen", "combiflam": "ibuprofen paracetamol", "voveran": "diclofenac",
          "aldactone": "spironolactone", "lasix": "furosemide", "amlong": "amlodipine", "thyronorm": "levothyroxine", "warf": "warfarin",
          "septran": "sulfamethoxazole trimethoprim", "bactrim": "sulfamethoxazole trimethoprim", "clarith": "clarithromycin", "flucon": "fluconazole",
          "alprax": "alprazolam", "zolfresh": "zolpidem", "ultracet": "tramadol paracetamol", "contramal": "tramadol", "nexito": "escitalopram",
          "sildenafil": "sildenafil", "manforce": "sildenafil", "sorbitrate": "isosorbide dinitrate", "monotrate": "isosorbide mononitrate",
          "ramistar": "ramipril", "cardace": "ramipril", "envas": "enalapril", "losar": "losartan", "kcl": "potassium chloride", "shelcal": "calcium",
          "digox": "digoxin", "lanoxin": "digoxin", "methotrexate": "methotrexate", "folitrax": "methotrexate", "simvas": "simvastatin"}

ALLERGY = {"penicillin": ("amoxicillin", "ampicillin", "cloxacillin", "piperacillin", "penicillin"),
           "sulfa": ("sulfamethoxazole", "sulfasalazine", "sulfadiazine"),
           "aspirin": ("aspirin", "ibuprofen", "diclofenac", "naproxen", "aceclofenac", "ketorolac", "mefenamic"),
           "nsaid": ("aspirin", "ibuprofen", "diclofenac", "naproxen", "aceclofenac", "ketorolac", "mefenamic"),
           "cephalosporin": ("cefixime", "cefuroxime", "ceftriaxone", "cefpodoxime", "cephalexin")}

ARB_ACE = ("telmisartan", "losartan", "olmesartan", "ramipril", "enalapril", "lisinopril")
NSAID = ALLERGY["nsaid"]
PAIRS = [
    (("warfarin",), ("aspirin",) + NSAID[1:], "Bleeding risk: an anticoagulant with aspirin or an NSAID."),
    (("clopidogrel",), ("omeprazole", "esomeprazole"), "Omeprazole blunts clopidogrel; pantoprazole is usually preferred."),
    (("spironolactone", "potassium chloride"), ARB_ACE, "High potassium risk with an ARB or ACE inhibitor."),
    (("sildenafil", "tadalafil"), ("isosorbide dinitrate", "isosorbide mononitrate", "nitroglycerin"), "Severe low blood pressure: a PDE-5 inhibitor with a nitrate."),
    (("simvastatin", "atorvastatin"), ("clarithromycin", "itraconazole", "ketoconazole"), "Statin muscle damage risk with this antibiotic or antifungal."),
    (("methotrexate",), ("trimethoprim", "sulfamethoxazole"), "Methotrexate toxicity with trimethoprim."),
    (("tramadol",), ("escitalopram", "sertraline", "fluoxetine", "paroxetine"), "Serotonin syndrome and seizure risk: tramadol with an SSRI."),
    (("alprazolam", "zolpidem", "clonazepam"), ("tramadol", "codeine"), "Breathing risk: a sedative with an opioid."),
    (("digoxin",), ("clarithromycin", "amiodarone", "verapamil"), "Raises digoxin levels."),
    (("levothyroxine",), ("calcium",), "Calcium cuts levothyroxine absorption; take them 4 hours apart."),
]


def _salt(db: Session, name: str) -> str:
    nm = (name or "").lower()
    m = db.scalar(select(CatalogMed).where(CatalogMed.name.ilike(f"{name.split(' ')[0]}%")).limit(1)) if name else None
    if m and m.salt:
        return m.salt.lower()
    stem = re.sub(r"[^a-z]", "", nm.split(" ")[0]) if nm else ""
    for k, v in BRANDS.items():
        if stem.startswith(k):
            return v
    return nm


def check(db: Session, items: list[dict], shared: dict | None) -> dict:
    new = [(i.get("name", ""), _salt(db, i.get("name", ""))) for i in items if i.get("name")]
    cur = []
    for m in (shared or {}).get("medicines") or []:
        nm = m.get("name") if isinstance(m, dict) else str(m)
        if nm and not any(nm.lower().split(" ")[0] == n.lower().split(" ")[0] for n, _ in new):
            cur.append((nm, _salt(db, nm)))
    out = []
    seen = {}
    for n, s in new:
        for part in re.split(r"[ +,/]+", s):
            if len(part) > 4 and part in seen and seen[part] != n:
                out.append({"kind": "duplicate", "text": f"{seen[part]} and {n} both contain {part}."})
            seen.setdefault(part, n)
    al = str((shared or {}).get("allergies") or "").lower()
    for k, drugs in ALLERGY.items():
        if k in al:
            for n, s in new:
                if any(d in s for d in drugs):
                    out.append({"kind": "allergy", "text": f"{n} ({s}) · allergic to {k} on the shared record."})
    both = new + cur
    for a, b, why in PAIRS:
        xa = [n for n, s in both if any(d in s for d in a)]
        xb = [n for n, s in both if any(d in s for d in b)]
        if xa and xb and (any(n in dict(new) for n in xa + xb)):
            out.append({"kind": "pair", "text": f"{xa[0]} + {xb[0]}: {why}"})
    uniq = list({o["text"]: o for o in out}.values())
    return {"warnings": uniq, "allergiesKnown": bool(al.strip()), "currentKnown": bool(cur) or bool((shared or {}).get("medicines")),
            "scope": "Checked these medicines against each other" + (", his shared allergies" if al.strip() else "") + (" and the medicines he takes now" if (shared or {}).get("medicines") else "") + "."}
