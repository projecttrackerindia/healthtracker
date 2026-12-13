"""9 Dec 2026 end-to-end check of the live app: fixes for what it found. Guards so they do not quietly come back."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
BODY = (WEB / "body.html").read_text(encoding="utf-8")
UH = (WEB / "uh.html").read_text(encoding="utf-8")
SW = (WEB / "sw.js").read_text(encoding="utf-8")


def test_body_files_still_load_when_cache_storage_fails():
    a = SW[SW.index("if(u.pathname.startsWith('/a/'))"):]
    a = a[:a.index("return}") + 7]
    assert "try{c=await caches.open(V)" in a and "catch(_){c=null}" in a, "a failing cache must fall back to the network"
    assert "if(r.ok&&c)c.put(" in a, "only write to a cache that opened"
    api = SW[SW.index("if(!SWR.test(u.pathname))return;"):SW.index("if(u.pathname.startsWith('/a/'))")]
    assert "try{c=await caches.open(V+'-api')" in api and "Response.error()" in api


def test_ask_answers_do_not_scroll_sideways():
    assert ".josc{overflow-y:auto;overflow-x:hidden;" in UH, "a 2 px sideways scroll cut the first letters of each answer line"


def test_home_card_is_as_tall_as_the_3d_view_on_short_phones():
    # fit() draws the phone canvas at least 240 px tall; the card behind it (and the spacer under it) must be at least as tall
    assert "Math.max(240,innerHeight*.52-ht-14)" in UH
    for el in (" #herobg{position:fixed;z-index:0;left:12px", "#pghud{position:fixed", "#kdhud{position:fixed"):
        rule = UH[UH.index(el):UH.index("}", UH.index(el))]
        assert "height:max(240px," in rule, f"{el} must not be shorter than the 3D view"
    assert ".spacer{height:max(calc(var(--ht,150px) + 254px)," in UH


def _latest(findings):
    if not shutil.which("node"):
        pytest.skip("node not installed")
    i = BODY.index("const TPT=")
    src = BODY[i:BODY.index("return out}", i) + len("return out}")]
    js = ("const RANK={high:3,low:2,normal:0,unknown:1};function fRank(f){return RANK[f.flag]||0}\n" + src +
          f"\nconst DATA={{findings:{json.dumps(findings)}}};console.log(JSON.stringify(latest()))")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_timed_sugar_tests_keep_every_time_point():
    fs = [{"test": "Glucose Tolerance Test (1 Hour)", "code": "ogtt", "value": 106, "flag": "normal", "date": "2026-11-27"},
          {"test": "Glucose Tolerance Test (1 ½ Hour)", "code": "ogtt", "value": 140, "flag": "normal", "date": "2026-11-27"},
          {"test": "Glucose Tolerance Test (2 Hour)", "code": "ogtt", "value": 131, "flag": "high", "date": "2026-11-27"},
          {"test": "Glucose Tolerance Test (2 Hour)", "code": "ogtt", "value": 118, "flag": "normal", "date": "2026-08-01"}]
    got = _latest(fs)
    assert [f["value"] for f in got] == [106, 140, 131], "the high 2-hour value was hidden behind the 1-hour one"


def test_same_test_twice_on_one_report_keeps_the_worse():
    fs = [{"test": "Haemoglobin", "code": "hb", "value": 12.1, "flag": "normal", "date": "2026-11-27"},
          {"test": "Haemoglobin", "code": "hb", "value": 9.8, "flag": "low", "date": "2026-11-27"}]
    assert [f["value"] for f in _latest(fs)] == [9.8]


def test_time_point_stays_in_the_name_and_review_results_get_a_next_step():
    assert "TPT('('+x+')')?' ('+x+')'" in BODY, "'(2 Hour)' must stay in the name so the three sugar rows differ"
    assert "fs.some(f=>f.review)?`<div class=\"ovns watch\">" in BODY, \
        "'For the doctor to review' must not be followed by 'Nothing to do until then'"


def test_plain_names_keep_the_time_point():
    if not shutil.which("node"):
        pytest.skip("node not installed")
    for src in (BODY, UH):
        i = src.index("const PLAIN=")
        j = src.index("function plainTest(t){", i)
        code = src[i:src.index("\n", j)]
        js = code + "\nconsole.log(JSON.stringify(['Glucose Tolerance Test (1 Hour)','Glucose Tolerance Test (1 ½ Hour)'," \
                    "'Glucose Tolerance Test (2 Hour)','Glycolated Heamoglobin (HbA1c)'].map(plainTest)))"
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
        assert out.returncode == 0, out.stderr
        names = json.loads(out.stdout)
        assert names[:3] == ["Glucose Tolerance Test (1 Hour)", "Glucose Tolerance Test (1 ½ Hour)", "Glucose Tolerance Test (2 Hour)"]
        assert "(" not in names[3]


# ---- second round (9 Dec, afternoon): the rest of the list -------------------------------------------------------------
BABY = (WEB / "baby.html").read_text(encoding="utf-8")


def test_a_medicine_said_with_its_form_but_no_strength_offers_the_card():
    import sys
    sys.path.insert(0, str(ROOT))
    from api import agent
    people = [{"id": "p1", "name": "Jyothsna", "self": True}, {"id": "p2", "name": "Prasanna", "rel": "husband"}]
    o = agent.parse_local("I take Iron tablet after lunch every day", people, "p1")
    assert o["intent"] == "add_medicine" and o["med"]["name"] == "Iron tablet" and o["med"]["times"] == ["13:00"]
    assert o["med"]["food"] == "After food" and "strength" in o["unsure"], "no strength was said, so the person checks it"
    o = agent.parse_local("Prasanna takes Vitamin D capsule every morning", people, "p1")
    assert o["intent"] == "add_medicine" and o["person"] == "p2" and o["med"]["name"] == "Vitamin D capsule"
    for q in ("Should I take iron tablet after lunch?", "What is the iron tablet for", "I take the tablet daily", "my sugar tablet after food"):
        assert agent.parse_local(q, people, "p1")["intent"] == "ask", q
    assert agent.parse_local("I took my iron tablet", people, "p1")["intent"] == "taken"


def test_answers_are_laid_out_the_same_in_every_language():
    from pathlib import Path as _P
    src = (ROOT / "api" / "agent.py").read_text(encoding="utf-8")
    assert "Layout is the same in every language" in src
    if not shutil.which("node"):
        pytest.skip("node not installed")
    code = UH[UH.index("function aiParas(t)"):UH.index("\n", UH.index("function aiParas(t)"))]
    te = ("మీరు ప్రస్తుతం 33 వారాల గర్భవతి. AFI 8.5 cm గా తక్కువగా ఉంది. రోజూ పుష్కలంగా నీరు తాగండి. "
          "స్వీట్లు, మైదా వంటివి నివారించండి. పూర్తి ప్లాన్ కోసం Dr. Umamaheswari గారిని సంప్రదించండి.") * 2
    out = subprocess.run(["node", "-e", code + f"\nconsole.log(JSON.stringify(aiParas({json.dumps(te)}).split('\\n')))"],
                         capture_output=True, text=True, timeout=20)
    paras = json.loads(out.stdout)
    assert len(paras) >= 3, "one long block must become short paragraphs"
    assert all("Dr." not in p or "Dr. Umamaheswari" in p for p in paras), "never split after 'Dr.'"
    assert any("8.5 cm" in p for p in paras), "never split inside a number"


def test_insurance_total_matches_the_cards():
    assert "inPol=c=>{" in UH and "`Limit within the ${inr(inPol(c))} policy`" in UH, \
        "a smaller limit on the same policy must say it is part of that policy, since the total counts the policy once"
    assert "+(inPol(c)?' limit':'')" in UH
    assert "String(c.name||'').length+String(c.plan).length<26" in UH, "long insurer + plan names wrapped under the next card"


def test_visits_heading_keeps_the_add_button_at_the_end():
    assert "H('No visit','booked yet '+pill('add'))" in UH


def test_sheet_without_a_done_button_has_no_empty_button():
    assert "<button data-ok>${onDone?'Done':''}</button>" not in UH


def test_pregnancy_view_shows_her_own_scan():
    assert "function pickScan(fs)" in BABY and "${scanRow()}<p class=mvt" in BABY and "<p class=tx>${esc(f.mother)}</p>${scanRow()}" in BABY
    assert "lab marked '+x.bad" in BABY and "send('report',{id:" in BABY
    assert "wk!==NOWWK" in BABY, "the scan belongs to this week only, not to weeks she slides to"
    assert "else if(a.act==='report'&&a.id)openReport(a.id)" in UH


def test_motion_label_never_covers_the_baby():
    assert "function nowPlace()" in BABY and "nowPlace();" in BABY
    assert "if(v!=='baby')$('now').style.opacity=0;" in BABY, "the label stayed on screen over the mother's body"
    assert "top=Math.max(150,(g?g.getBoundingClientRect().bottom:162)+10)" in BABY


def test_conditions_and_milk_teeth_stay_off_until_licensed_models_arrive():
    o2 = (WEB / "organs2.js").read_text(encoding="utf-8")
    assert "const O2_COND_ON=false,O2_MILK_ON=false;" in o2
    assert "function o2CondList(o){if(!O2_COND_ON)return[];" in o2 and "if(o==='teeth'&&O2_MILK_ON)" in o2


# ---- third round (9 Dec, evening) ---------------------------------------------------------------------------------------
def test_3d_downloads_retry_when_they_stall_and_say_so_when_they_cannot():
    for src in (BODY, UH):
        assert "async function grab(u,tries=3)" in src and "setTimeout(()=>ac.abort(),20000)" in src
        assert "async function gunz(u){const b=await grab(u);" in src
    assert "grabJson(s[1])" in BODY and "grabJson(names)" in UH
    assert "function bootFail(d)" in BODY and "boot(d).catch(err=>{console.error('[body] boot failed',err);bootFail(d)})" in BODY
    assert "Couldn’t load the 3D body. Check your connection." in BODY
    assert 'class=\\"lretry\\" data-onclick=\\"this.parentNode.textContent' in UH or 'class="lretry"' in UH


def test_scan_due_date_is_shown_beside_the_app_date():
    if not shutil.which("node"):
        pytest.skip("node not installed")
    i = UH.index("function scanEdd(p)")
    code = UH[i:UH.index("\nfunction pregBar", i)]
    js = ("const preg=p=>p.preg,recKind=r=>/scan/i.test(r.title)?'scans':'lab';const REC={p1:[{kind:'report',title:'Obstetric Scan',day:'"
          + __import__("datetime").date.today().isoformat() + "',id:'r1',impression:'Single live foetus. U/S EDD: 21-01-2027. AFI 8cm.'}]};\n"
          + code + "\nconsole.log(JSON.stringify(scanEdd({id:'p1',preg:1})));REC.p1[0].impression='EDD 31-02-2027';console.log(JSON.stringify(scanEdd({id:'p1',preg:1})))")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
    a, b = out.stdout.strip().splitlines()
    got = json.loads(a)
    assert got["rid"] == "r1" and got["d"].startswith("2027-01-2"), got
    assert b == "null", "an impossible date is ignored"
    assert "Your doctor decides which date to follow." in UH and "Math.abs(se.d-due)>=3*864e5" in UH


def test_automatic_deploy_ships_only_green_commits():
    root = ROOT / "deploy" / "vm"
    a = (root / "autoship.sh").read_text(encoding="utf-8")
    assert "check-runs" in a and r"^(test \(part \d of 4\)|phones)$" in a and 'conclusion") not in ("success",)' in a
    assert "autoship.off" in a and "flock -n 9" in a and "rejected" in a and "AUTOSHIP=1 bash" in a
    i = (root / "autoship-install.sh").read_text(encoding="utf-8")
    assert "OnUnitInactiveSec=5min" in i and "systemctl enable --now urbanhealth-autoship.timer" in i
    v = (root / "vm-ship.sh").read_text(encoding="utf-8")
    assert '[ -w /opt/urbanhealth/autoship/lock ]' in v, "a ship by hand and an automatic one never run at once"
    for f in ("autoship.sh", "autoship-install.sh", "vm-ship.sh"):
        assert subprocess.run(["bash", "-n", str(root / f)]).returncode == 0, f


def test_deep_health_reports_yes_no_only_and_is_cached():
    src = (ROOT / "server.py").read_text(encoding="utf-8")
    i = src.index('@app.get("/api/health/deep"')
    body = src[i:src.index("# ----", i)]
    assert "time.time() - _DEEP[\"t\"] < 900" in body, "cached, so it can never be used to spend AI calls"
    assert "error" not in body.split("v = {", 1)[1], "no error text leaves the server"


def test_new_adults_can_finish_sign_up():
    # two functions named ageOf: the later (person) one replaced the date one, so ageOf('1984-03-15') was null and null<18 held
    assert "function ageFromDob(dob)" in UH and "if(ageFromDob(f.get('dob'))<18)return under18Card(" in UH
    if not shutil.which("node"):
        pytest.skip("node not installed")
    i = UH.index("function ageFromDob(dob)")
    code = UH[i:UH.index("\n", i)]
    out = subprocess.run(["node", "-e", code + "\nconsole.log(JSON.stringify([ageFromDob('1984-03-15')>=18, ageFromDob('2015-06-01')<18, ageFromDob('')]))"],
                         capture_output=True, text=True, timeout=20)
    assert json.loads(out.stdout) == [True, True, 99]


@pytest.mark.parametrize("name", ["uh.html", "body.html", "baby.html", "organs2.js", "fetal.js"])
def test_no_function_is_declared_twice(name):
    """A second 'function x(' silently replaces the first everywhere on the page."""
    src = (WEB / name).read_text(encoding="utf-8")
    names = re.findall(r"(?:^|[;}\s])(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(", src, flags=re.M)
    dup = sorted({n for n in names if names.count(n) > 1})
    assert not dup, f"declared more than once in {name}: {dup}"


def test_report_next_step_ignores_reference_ranges():
    # the demo report's summary said "below normal reference ranges": 'refer' matched inside 'reference',
    # so the card showed the cholesterol line and hid the sugar one
    if not shutil.which("node"):
        pytest.skip("node not installed")
    i = UH.index("function reportNext(r)")
    code = "const STI={doc:'<svg></svg>'};const esc=s=>s;" + UH[i:UH.index("\n/* Page 2", i)]
    summ = ("This test report shows mildly elevated fasting blood glucose and HbA1c levels. "
            "Total cholesterol and LDL are mildly elevated, while vitamin D is below normal reference ranges. "
            "Please discuss these findings with your doctor for clinical correlation and guidance.")
    js = code + "\nconsole.log(JSON.stringify([reportNext({summary:%s}), reportNext({impression:'Referred to cardiology.'}), reportNext({impression:'Kindly refer to physician.'})]))" % json.dumps(summ)
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20).stdout)
    assert "reference ranges" not in out[0] and "clinical correlation" in out[0]
    assert "Referred to cardiology" in out[1] and "refer to physician" in out[2]


def test_in_range_values_keep_their_units():
    assert "String(f.unit).length<4" not in UH, "mg/dL, cells/cumm and pg/mL were dropped from green rows"
    assert "<span class=\"rrok\"><span class=\"rrv\"><b>${esc(numIN(f.value))}</b><em>${f.unit&&String(f.unit).length<=10?esc(f.unit):''}</em></span><span class=\"ovp\">${STI.ok}In range</span></span>" in UH
    assert ".rrok{display:flex;flex-direction:column;align-items:flex-end" in UH, "value above the pill, so long names keep their width"
    if not shutil.which("node"):
        pytest.skip("node not installed")
    i = UH.index("const numIN=")
    out = subprocess.run(["node", "-e", UH[i:UH.index("\n", i)] + "\nconsole.log(JSON.stringify([numIN(7800),numIN(2.4),numIN('7,800'),numIN(250000)]))"],
                         capture_output=True, text=True, timeout=20)
    assert json.loads(out.stdout) == ["7,800", 2.4, "7,800", "2,50,000"]


def test_health_card_fills_from_the_first_report():
    # photo-first start promised "the profile steps come after, already filled from it"; the AI read sex/age but the card ignored it
    assert "pr0={...(rp?rp.o:{}),...Object.fromEntries(" in UH and "profileForm(pr0,{nameVal:(me&&me.name)||ME.user.name,rel:false})" in UH
    if not shutil.which("node"):
        pytest.skip("node not installed")
    i, j = UH.index("function fromReport(pid)"), UH.index("function onbNext(){")
    js = "const esc=s=>s;const REC={a:[{created:'2026-12-09',lab:'Demo Diagnostics Laboratory, Chennai',patient:{name:'X',age_years:42,sex:'Male',blood_group:'O +ve',height_cm:172,weight_kg:78}}],b:[{patient:{age_years:35}}],c:[{}]};" + UH[i:j] + \
         "\nconst a=fromReport('a');console.log(JSON.stringify([a.o,rpNote(a,a.o),rpNote(a,{...a.o,dob:'1984-03-15'}),rpNote(fromReport('b'),{}),fromReport('c'),fromReport('zz')]))"
    o, note, withdob, ageonly, none1, none2 = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20).stdout)
    assert o == {"sex": "male", "blood": "O+", "height": "172", "weight": "78"}, "the name is never taken from the lab"
    assert "Filled in from your Demo Diagnostics Laboratory report: sex, blood group, height, weight. Check each one." in note and "age as 42" in note
    assert "age as" not in withdob
    assert "Your report gives your age as 35, so add your date of birth." in ageonly
    assert none1 is None and none2 is None


def test_no_one_is_asked_the_same_consent_twice():
    # AI reading was allowed on the Smart reading sheet, then step 3 of sign-up asked again as if undecided
    assert "function permsSeed(){" in UH
    assert "if(step===2){PSEL=PSEL||{};permsSeed();wrap(" in UH
    assert "PSEL={};permsSeed();PGNEXT=next||null;" in UH


def test_own_health_card_and_contact_rows():
    assert "profileForm(pr0,{nameVal:(me&&me.name)||ME.user.name,rel:false})" in UH, "no 'relation to you' on your own card"
    assert "<div class=\"sub\">${esc(fmtPhone(c.phone))}</div>${c.email?" in UH, "phone and email on their own lines: the email broke mid-word"
    assert "style=\"white-space:nowrap;display:inline-block;margin-top:6px\">${i?'#'+(i+1):'Called first'}" in UH
    assert "opposite the temple" not in UH and "gate code, dog" not in UH, "placeholders were cut off on phones"


def test_prediabetes_range_is_shown_as_a_range_not_a_diagnosis():
    i = BODY.index("function conds(){")
    body = BODY[i:BODY.index("\nfunction condSeg", i)]
    d, p = body.index("n:'Diabetes'"), body.index("n:'Prediabetes range'")
    assert d < p and "else if((a1!=null&&a1>=5.7)||(fg!=null&&fg>=100))" in body
    for l in ("te", "ta", "hi"):
        pack = (WEB / "i18n" / f"{l}.js").read_text(encoding="utf-8")
        assert '"Prediabetes range":' in pack and '"Landmark (optional)":' in pack


def test_3d_titles_fit_on_one_line():
    # "Sugar in the prediabetes range" wrapped to two lines and ran over the body's head and shoulders
    assert "$('#ttl').textContent=t;$('#ln').innerHTML=ln||'';fitTtl()}" in BODY and "function fitTtl(){" in BODY
    assert "f>22" in BODY, "never smaller than 22px"


def test_sos_hint_is_not_squeezed():
    # 10 Dec phone recording: the old rule pinned the hint's bottom (bottom:74px) and the new one its top, so the
    # black pill was 14px tall and "Hold for 1 second" spilled out white-on-white under it
    i = UH.index("#sos5.cfsos .tip{")
    rule = UH[i:UH.index("}", i)]
    assert "top:calc(100% + 8px)" in rule and "bottom:auto" in rule


def test_menu_dot_follows_the_inbox():
    # the dot was drawn only with the top bar, so it stayed after the note was read and a new note showed no dot
    assert "function cfDot(){" in UH
    i = UH.index("async function pollInbox(){")
    assert "try{cfDot()}catch(_){}" in UH[i:UH.index("\n", i)]
    if not shutil.which("node"):
        pytest.skip("node not installed")
    j = UH.index("function cfDot(){")
    fn = UH[j:UH.index("\nasync function pollInbox", j)]
    js = """let BOX={unread:0};const kids=[];const m={attrs:{},querySelector:()=>kids[0]||null,insertAdjacentHTML(){kids.push({remove(){kids.pop()}})},setAttribute(k,v){this.attrs[k]=v}};
global.document={getElementById:()=>m};""" + fn + """
const out=[];BOX.unread=2;cfDot();out.push(kids.length,m.attrs['aria-label']);cfDot();out.push(kids.length);BOX.unread=0;cfDot();out.push(kids.length,m.attrs['aria-label']);console.log(JSON.stringify(out))"""
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20).stdout)
    assert out == [1, "Menu: your places, search, family and privacy. 2 new notifications", 1, 0, "Menu: your places, search, family and privacy"]


def test_sign_in_picture_never_shows_a_broken_image():
    # 10 Dec iPhone screenshot: the sign-in card showed the "?" broken-image glyph after a dropped request
    fx = (ROOT / "site" / "authfx.js").read_text(encoding="utf-8")
    assert "im.addEventListener('error'" in fx and "im.style.visibility = 'hidden'" in fx
    assert "'/brand/auth-blue.webp'" in (WEB / "sw.js").read_text(encoding="utf-8"), "kept in the offline cache"


def test_time_points_stay_on_every_3d_name():
    # "Glucose Tolerance Test" on the pin and in "Most important" could be the 1-hour or the 2-hour value
    assert ".test.replace(/\\s*\\(.*\\)/,'')" not in BODY and "f.test.split('(')[0]" not in BODY
    assert "function tName(t){" in BODY
    i = BODY.index("function tags(list)")
    assert "TPT('('+x+')')?' ('+x+')':''" in BODY[i:i + 900]


def test_range_bar_labels_and_review_reason():
    i = BODY.index("function ovRange(f)")
    fn = BODY[i:BODY.index("\nfunction ovTrendLine", i)]
    assert "const lr=(pos(lo)+pos(hi))/2,me=pos(v)" in fn, "each label under its own part of the bar"
    assert "Why “Doctor to review”: ${esc(ovNote({review:true}))}" in BODY, "the reason shows even when another value is out of range"
    assert "row('lock',CFX.phone,'Lock screen privacy'" in UH


def test_bug_sweep_dec10():
    # sweep of every main screen on iPhone 15 and a 360px Android, 10 Dec
    assert ".test.replace(/\\s*\\(.*\\)/,'')" not in UH, "time points ('(2 Hour)') kept on Home, Ask, insights and the 5-step card"
    assert "function tName(t){" in UH
    assert "({records:'Lab',meds:'Medicine',visits:'Visits',food:'Food & Move',family:'Family'})[S.tab]" in UH, "Food & Move heading read ' · Jyothsna'"
    assert "return tab?tab+(nm&&S.tab!=='cover'?' · '+nm:''):nm}" in UH
    assert "esc(c.email).replace('@','@<wbr>')" in UH, "long emails break after the @, not mid-word"
    assert "body.cfui:has(.ufx-bar) #sheet::after{content:'';display:block;height:72px}" in UH, "the last card scrolls clear of the Android app bar"
    if not shutil.which("node"):
        pytest.skip("node not installed")
    i = UH.index("const gbShort=t=>")
    js = UH[i:UH.index("\n", i)] + "\nconsole.log(JSON.stringify(['Glucose Tolerance Test (2 Hour)','OGTT','Fasting Blood Sugar','SGPT (ALT)'].map(gbShort)))"
    assert json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20).stdout) == ["2-hour test", "tolerance test", "fasting", "ALT"]
