"""Search: the favicon set every public page links, the verification tags, and the feature pages.

The feature pages answer the searches families actually make ("lab report explained", "medicine reminder app",
"hospital bag checklist") with one page each, rendered here on the server: plain HTML, no script, system-light, so
they are fast on a slow phone and fully readable by a crawler. Every line describes something the app does today;
nothing here diagnoses, promises a price or quotes a rating. Home lab tests and doctor visits get their pages when
they open in Chennai (the city and partner pages in api/public_pages.py already cover them once partners are live).

Each page carries a BreadcrumbList and, because every page shows its questions and answers on the page, an FAQPage.
"""
from __future__ import annotations

import html
import json
import os
import re

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

r = APIRouter()
E = html.escape

# Google shows a site's icon in results only from a crawlable file on the same host linked from the home page; an
# inline data: icon is ignored. 48 px multiples, plus the vector one for browsers and a 180 px square for iOS.
ICON_LINKS = ('<link rel="icon" href="/favicon.ico" sizes="48x48">'
              '<link rel="icon" href="/favicon.svg" type="image/svg+xml">'
              '<link rel="icon" href="/favicon-96x96.png" type="image/png" sizes="96x96">'
              '<link rel="icon" href="/favicon-192x192.png" type="image/png" sizes="192x192">'
              '<link rel="apple-touch-icon" href="/apple-touch-icon.png">')
FAVICONS = {"favicon.ico": "image/x-icon", "favicon.svg": "image/svg+xml", "favicon-48x48.png": "image/png",
            "favicon-96x96.png": "image/png", "favicon-192x192.png": "image/png", "apple-touch-icon.png": "image/png"}

# Search Console / Bing Webmaster verification by meta tag, for when DNS verification is not possible. The value is
# only the token Google or Bing shows, so anything else is refused rather than written into the page.
VERIFY = (("GOOGLE_SITE_VERIFICATION", "google-site-verification"), ("BING_SITE_VERIFICATION", "msvalidate.01"))
_TOKEN = re.compile(r"^[A-Za-z0-9_\-]{8,128}$")


def verification_meta() -> str:
    out = []
    for env, name in VERIFY:
        for tok in (os.getenv(env) or "").replace(",", " ").split():
            if _TOKEN.match(tok):
                out.append(f'<meta name="{name}" content="{E(tok)}">')
    return "".join(out)


def same_as() -> list[str]:
    """The brand's own profiles (Instagram, LinkedIn, YouTube, Play Store...) for the Organization's sameAs, from
    ORG_SAME_AS (comma-separated https URLs). Empty until the profiles exist: a link to nothing helps no one."""
    return [u.strip() for u in (os.getenv("ORG_SAME_AS") or "").split(",") if re.match(r"^https://[^\s\"<>]+$", u.strip())]


# --------------------------------------------------------------------------------------------------------------------
# Feature pages
# --------------------------------------------------------------------------------------------------------------------
UPDATED = "2026-12-12"   # change with the copy; the sitemap's lastmod for these pages comes from here
# A page whose words change on their own carries its own "updated" date, so the other pages keep theirs.
# server.PAGE_UPDATED should read page_updated(p) rather than UPDATED (server.py is outside the SEO agent's scope).


def page_updated(path: str) -> str:
    return PAGES[path].get("updated", UPDATED)

SIGNUP = "/app?auth=signup"

PAGES: dict[str, dict] = {
    "/lab-report-explained": {
        "nav": "Lab reports explained",
        "title": "Blood Test Report Explained in Plain Words | Urban Health",
        "desc": "Photo or PDF of any blood test report in, plain words out. Urban Health checks every value against its range and shows it on the organ it belongs to.",
        "kicker": "Lab reports",
        "h1": "Your lab report, explained in plain words",
        "lead": "Take a photo of any lab report, or upload the PDF. Every value is read, checked against its normal range, and placed on the organ it belongs to, so you can see at a glance what is fine and what to ask your doctor about.",
        "sections": [
            ("What you see after you add a report", "<ul>"
             "<li><b>Every value, labelled.</b> In range, a little high, high or low, checked against its normal range.</li>"
             "<li><b>On the body.</b> Cholesterol sits on the heart, SGPT on the liver, HbA1c and fasting sugar with the pancreas, so a long report becomes one picture.</li>"
             "<li><b>Compared with last time.</b> If your SGPT went from 41 to 58 since March, you see that change, not just today's number.</li>"
             "<li><b>Good news said clearly.</b> Most results are fine, and the app says so, so your attention goes only where it is needed.</li>"
             "<li><b>A reminder to recheck.</b> When a value needs a repeat test, you can set the reminder in the same place.</li></ul>"),
            ("Reports from any lab or hospital", "<p>It does not matter which lab did the test. A clear photo of the printed report or the PDF the lab emailed you is enough. "
             "Common panels like the complete blood count (haemoglobin), lipid profile (total cholesterol, LDL), liver function (SGPT/ALT), thyroid (TSH) and diabetes tests (HbA1c, fasting sugar) "
             "are followed across every report you add, so you can see the trend for each value over the years.</p>"),
            ("How to read a blood test report yourself", "<p>Most Indian lab reports print the same four columns:</p><ul>"
             "<li><b>Test</b>: what was measured, for example haemoglobin or TSH.</li>"
             "<li><b>Result</b>: your value, with its <b>unit</b> (g/dL, mg/dL, mIU/L). Compare values only when the units match.</li>"
             "<li><b>Reference range</b> (sometimes called the biological reference interval): the range the lab expects for most healthy people. "
             "It can differ from lab to lab, and by age and sex, which is why Urban Health checks your result against the range printed on your own report.</li>"
             "<li><b>Flag</b>: many labs print <b>H</b> (high) or <b>L</b> (low), or a star, next to a value outside the range. Urban Health keeps the lab's own flag.</li></ul>"
             "<p>A value just outside the range does not by itself mean something is wrong. Your doctor reads it together with your symptoms, your medicines and your other results.</p>"),
            ("Scan reports and your next visit", "<p>For an X-ray, ultrasound, CT, MRI or ECG report, the doctor's impression is kept exactly as it is printed, next to your blood reports. "
             "Before a visit, <b>Prepare for the visit</b> puts your medicines, your recent results and your own questions on one page, so nothing is forgotten in the consulting room.</p>"),
            ("For the whole family", "<p>Add reports for your parents, your partner and your children. Each person has their own record and their own body view, "
             "and each person decides what the rest of the family can see.</p>"),
            ("What it does not do", "<p>Urban Health helps you understand and organise your results. It does not diagnose and does not replace your doctor. "
             "Take your questions, and the report, to your doctor; the app makes it easier to show them everything in one place.</p>"),
        ],
        "faq": [
            ("Is Urban Health free?", "Yes. Urban Health is free for families. Labs, pharmacies, clinics and hospitals pay for the software they use; families are never charged."),
            ("Will it tell me if something is wrong?", "It shows which values are outside their normal range and explains in plain words what each one is about. It does not diagnose. Talk to your doctor about any result that worries you."),
            ("What do H and L mean on my lab report?", "H means the result is higher than the lab's reference range and L means it is lower. A value just outside the range does not by itself mean something is wrong; ask your doctor what it means for you."),
            ("Why is the normal range different on reports from different labs?", "Each lab sets its range for its own machines and methods, and some ranges change with age and sex. That is why Urban Health uses the range printed on your own report."),
            ("Who can see my reports?", "Only you, and the family members you choose. Each person owns their record and can change who sees it at any time. Records are stored in India."),
            ("Can I use it in Tamil, Telugu or Hindi?", "Yes. The app can be used in English, Tamil, Telugu and Hindi."),
        ],
        "related": ["/family-health-records", "/medicine-reminder-app", "/pregnancy-week-by-week"],
        "updated": "2026-12-13",
    },
    "/family-health-records": {
        "nav": "Family health records",
        "title": "Family Health Records App for Indian Families | Urban Health",
        "desc": "Every family member's lab reports, prescriptions and medicines in one app. Each person controls what they share. Free for families, records stored in India.",
        "kicker": "Health records",
        "h1": "Your whole family's health records, in one place",
        "lead": "Lab reports in one phone, prescriptions in a drawer, scan reports in a hospital file: Urban Health brings them together, with a separate record for everyone you care for.",
        "sections": [
            ("One record for each person", "<p>Add yourself, your partner, your parents and your children. Each person gets their own record: reports, medicines, and for children, height and vaccines. "
             "Everyone you love in one app, without mixing up whose report is whose.</p>"),
            ("A health record for your child", "<p>A child's record keeps the vaccine schedule and a growth chart that follow their age. Add the vaccines already given, and the app shows what is due now or "
             "to catch up on. Take it to the doctor with the rest of your child's reports and medicines.</p>"),
            ("Reports you can actually read", "<p>Every lab report you add is read and explained in plain words, and its values are followed over time. "
             "<a href=\"/lab-report-explained\">See how lab reports are explained</a>.</p>"),
            ("Medicines and reminders", "<p>Medicines are read straight from the prescription and turned into reminders for whoever takes them. "
             "<a href=\"/medicine-reminder-app\">More about medicine reminders</a>.</p>"),
            ("Your record, your choice", "<ul><li>Each person decides what the rest of the family can see, and can change it any time.</li>"
             "<li>Records are stored in India.</li>"
             "<li>You can delete your account and your data whenever you want. <a href=\"/delete-account\">How to delete your account</a>.</li></ul>"),
            ("Ready for an emergency", "<p>Your Medical ID (blood group, allergies and the medicines you take) is ready for paramedics, and one press of SOS calls 108 and tells your family where you are. "
             "<a href=\"/emergency-sos-app\">How SOS works</a>.</p>"),
        ],
        "faq": [
            ("Can I keep records for my parents and children?", "Yes. Each family member gets their own record. Adults can have their own sign-in and decide what they share with the family."),
            ("Can I keep my child's vaccine record in the app?", "Yes. A child's record has a vaccine schedule and growth chart that follow their age. Add the vaccines already given, and the app shows which are due or to catch up on. It does not replace your child's doctor."),
            ("Is my family's health data safe?", "Each person owns their record and chooses who sees it. Records are stored in India, and you can delete your account and data at any time."),
            ("What does it cost?", "Nothing. Urban Health is free for families."),
            ("Does it work on Android and iPhone?", "Yes. There is an Android app, and Urban Health also runs in the browser on any phone, including iPhone."),
        ],
        "related": ["/lab-report-explained", "/medicine-reminder-app", "/emergency-sos-app"],
        "updated": "2026-12-18",
    },
    "/medicine-reminder-app": {
        "nav": "Medicine reminders",
        "title": "Medicine Reminder App for the Whole Family | Urban Health",
        "desc": "Medicine reminders for you, your parents and your children, read straight from the prescription, with a nudge when stock runs low. Free for families.",
        "kicker": "Medicines",
        "h1": "Never miss a dose, for anyone in the family",
        "lead": "Photograph the prescription and Urban Health sets up the reminders. Everyone in the family gets their own, and you get a gentle nudge before a strip runs out.",
        "sections": [
            ("From prescription to reminders", "<p>Medicines are read straight from the prescription: the name, how much and when. Check them, and the reminders are ready. "
             "Each dose is one tap when you take it.</p>"),
            ("For everyone you look after", "<p>Your father's blood pressure tablets, your mother's thyroid tablet, your child's syrup: each person has their own list and their own reminders. "
             "If a parent agrees, you can see whether they took their morning dose. Family can see doses only if each person allows it.</p>"),
            ("Before the strip runs out", "<p>The app counts what is left and tells you when it will run out, so you can reorder in time instead of finding an empty strip at night.</p>"),
            ("A second look at new medicines", "<p>Every new medicine is checked against what you already take. For example, calcium and thyroxine are best kept about four hours apart, so thyroxine is absorbed fully. "
             "These notes help you ask the right question; always follow your doctor's prescription.</p>"),
        ],
        "faq": [
            ("Is the medicine reminder free?", "Yes. Urban Health is free for families."),
            ("Can I set reminders for my parents on my phone?", "Yes. Add them to your family. If they use their own phone, they get their own reminders and choose whether you can see their doses."),
            ("Does the app change my dose?", "No. It reminds you of what your doctor prescribed. Never change a dose without asking your doctor."),
            ("Does it work in Tamil?", "Yes. The app can be used in English, Tamil, Telugu and Hindi."),
        ],
        "related": ["/family-health-records", "/lab-report-explained", "/emergency-sos-app"],
    },
    "/pregnancy-week-by-week": {
        "nav": "Pregnancy week by week",
        "title": "Pregnancy Week by Week, with a 3D Baby | Urban Health",
        "desc": "Follow your pregnancy week by week with a 3D view of your baby, a kick counter from week 28, signs to call your doctor about, and a hospital bag checklist.",
        "kicker": "Pregnancy",
        "h1": "Your pregnancy, week by week",
        "lead": "Nine months, followed one week at a time: see your baby grow in 3D, count kicks in the third trimester, and keep your reports and hospital bag ready, together with your partner.",
        "sections": [
            ("Watch your baby grow", "<p>Set your due date and Urban Health shows where you are: the week, the trimester, and a 3D model of your baby at that stage, from the early weeks to week 40.</p>"),
            ("Kick counter from week 28", "<p>From week 28, count your baby's movements in the app with one tap for each kick. Your doctor will tell you what to look for; if your baby is moving less than usual, call them.</p>"),
            ("When to call your doctor", "<p>Don't wait for your next visit if you notice:</p><ul><li>Bleeding, or fluid leaking</li><li>Baby moving less than usual</li>"
             "<li>Bad headache, blurred vision or a swollen face</li><li>Fever, or strong pain in the belly</li></ul><p>In an emergency, call 108 for an ambulance.</p>"),
            ("Scans, reports and the hospital bag", "<p>Keep every scan and blood report in one place to show your doctor. When the time comes, the "
             "<a href=\"/hospital-bag-checklist\">hospital bag checklist</a> is shared with your partner, so you both see what is packed.</p>"),
        ],
        "faq": [
            ("Is the pregnancy tracker free?", "Yes. Urban Health is free for families."),
            ("Can my partner follow along?", "Yes. Add your partner to the family; they see the same hospital bag list, and what else you choose to share."),
            ("Does it replace my antenatal check-ups?", "No. Keep every check-up with your doctor. The app helps you keep track between visits and keep your reports in one place."),
        ],
        "related": ["/hospital-bag-checklist", "/family-health-records", "/lab-report-explained"],
    },
    "/hospital-bag-checklist": {
        "nav": "Hospital bag checklist",
        "title": "Hospital Bag Checklist for Delivery (India) | Urban Health",
        "desc": "What to pack in your hospital bag for delivery: documents, things for the mother, baby and partner, and C-section extras. A checklist to have ready by week 36.",
        "kicker": "Pregnancy",
        "h1": "Hospital bag checklist for delivery",
        "lead": "This hospital bag list for delivery (some call it a delivery bag packing list) covers documents, mother, baby and partner. Have the bag packed and by the door by week 36. Start with the documents; they are the ones people forget.",
        "sections": [
            ("Documents", "<ul><li>ID proof (Aadhaar)</li><li>Hospital file and all scan reports</li><li>Health insurance card</li><li>Blood group report</li><li>MCP card (Mother and Child Protection card), if you have one</li><li>Birth plan, if you have one</li></ul>"),
            ("For the mother", "<ul><li>3 front-opening nighties</li><li>Maternity pads</li><li>2 nursing bras</li><li>Toiletries and hair ties</li><li>Slippers and socks</li>"
             "<li>Shawl or dupatta</li><li>Phone charger, with a long cable</li><li>Snacks and a water bottle</li></ul>"),
            ("For the baby", "<ul><li>5 soft cotton outfits</li><li>Newborn nappies</li><li>2 soft towels</li><li>Swaddle cloths</li><li>Caps, socks and mittens</li>"
             "<li>Baby wipes or cotton</li><li>Car seat, if driving home</li></ul>"),
            ("For your partner", "<ul><li>Change of clothes</li><li>Cash, and UPI ready</li><li>A list of phone numbers</li><li>Snacks for the long night</li></ul>"),
            ("If you are having a C-section", "<p>Pack everything above, and add a few things for a more comfortable recovery:</p><ul>"
             "<li>High-waisted or disposable underwear one size up, so it sits above the stitches</li>"
             "<li>A belly support belt; ask your doctor when you can start wearing it</li>"
             "<li>Loose, front-opening nighties that do not press on your tummy</li>"
             "<li>A few extra sets of clothes and pads, as the hospital stay is often longer; ask your hospital how many days to plan for</li>"
             "<li>Slip-on footwear, so you do not have to bend down</li></ul>"
             "<p>If you are not sure yet how the baby will be born, pack for a normal delivery and keep these few extras ready at home.</p>"),
            ("Twins, and cooler months", "<p>Expecting twins? Double the baby list. For a birth between November and February, add an extra set of caps and socks, "
             "and a warm blanket for the journey home.</p>"),
            ("Tick it off together", "<p>In the Urban Health app this list is shared: you and your partner see the same ticks, so nothing is packed twice or forgotten. "
             "Your hospital may ask for a few more things; follow their list too.</p>"),
            ("Or have the bag delivered", "<p>Prefer not to shop for it? The <a href=\"/hospital-bag\">Urban Health hospital bag</a> brings the essentials for you and your baby to your door before week 36. "
             "Take the complete bag or build your own: choose C-section and a belly support belt is added, choose twins and the baby items are doubled, "
             "and anything your hospital already provides is taken off.</p>"),
        ],
        "faq": [
            ("When should I pack my hospital bag?", "Aim to have it packed and by the door by week 36, so you are ready if the baby comes early."),
            ("Which documents do I need for delivery?", "Carry ID proof (Aadhaar), your hospital file with all scan reports, your health insurance card, your blood group report and your birth plan if you have one. Ask your hospital whether they need anything else."),
            ("What extra should I pack for a C-section?", "High-waisted or disposable underwear one size up, a belly support belt (ask your doctor when to start wearing it), loose front-opening nighties, slip-on footwear, and a few extra sets of clothes and pads for a longer stay."),
            ("What should I pack for my baby in the hospital bag?", "About 5 soft cotton outfits, newborn nappies, 2 soft towels, swaddle cloths, caps, socks and mittens, baby wipes or cotton, and a car seat if you are driving home. Expecting twins: double the baby list."),
            ("Do I need to buy everything new?", "No. Use what you have. The list is a reminder of what to carry, not a shopping list."),
        ],
        "related": ["/pregnancy-week-by-week", "/hospital-bag", "/family-health-records"],
        "updated": "2026-12-19",
    },
    "/emergency-sos-app": {
        "nav": "Emergency SOS",
        "title": "Emergency SOS App: Call 108 and Alert Family | Urban Health",
        "desc": "Hold one button: Urban Health calls 108 and shares your live location with your family, with your Medical ID ready for the paramedics. Free for families.",
        "kicker": "Emergency",
        "h1": "Help, with one press",
        "lead": "In an emergency there is no time to unlock a phone, find a number and explain where you are. Hold SOS for one second and Urban Health does those three things for you.",
        "sections": [
            ("What happens when you hold SOS", "<ol><li><b>108 is called</b>, on speaker, so you can talk with your hands free.</li>"
             "<li><b>Your family is told where you are</b>, with a link to your live location.</li>"
             "<li><b>Your Medical ID is ready</b> for the paramedics: blood group, allergies and the medicines you take.</li>"
             "<li><b>The nearest hospital with an emergency room</b> is shown, with directions shared.</li></ol>"
             "<p>If it was a mistake, one tap on \"I'm safe\" cancels it.</p>"),
            ("Even when the phone is locked", "<p>Put your Medical ID on your lock screen, so paramedics can see your blood group, allergies and medicines without unlocking your phone.</p>"),
            ("Set it up before you need it", "<p>Fill in your Medical ID and choose who in the family is told. It takes a minute, and it is the minute that matters most when something goes wrong. "
             "Your Medical ID is part of your <a href=\"/family-health-records\">family health record</a>.</p>"),
            ("Know the numbers", "<p>In India, call <a href=\"tel:112\">112</a> for any emergency, or <a href=\"tel:108\">108</a> for an ambulance. Urban Health helps you reach help faster; it does not replace these services.</p>"),
        ],
        "faq": [
            ("Is the SOS feature free?", "Yes. Urban Health is free for families."),
            ("Who gets my location?", "Only the family members you choose, and only during an SOS. Location stays live for the next hour, and you can cancel at any time."),
            ("What is a Medical ID?", "A short card with your blood group, allergies and regular medicines, shown to paramedics during an emergency, including from the lock screen."),
        ],
        "related": ["/family-health-records", "/blood-donors", "/medicine-reminder-app"],
    },
    "/blood-donors": {
        "nav": "Blood donors",
        "title": "Register as a Blood Donor in Chennai | Urban Health",
        "desc": "Turn on blood donor in your Medical ID. When a verified hospital or blood bank near you needs your group, you get a notice. Nothing is shared unless you offer.",
        "kicker": "Blood donation",
        "h1": "Be there when a hospital near you needs blood",
        "lead": "Switch on \"blood donor\" in your Medical ID. When a hospital or blood bank near you needs your blood group, you hear about it, and you decide whether to go. We are starting in Chennai.",
        "sections": [
            ("How it works", "<ol><li><b>You opt in.</b> Turn on blood donor in your Medical ID and agree to be contacted. We keep your blood group, first name, phone, rough location and the date you last donated.</li>"
             "<li><b>A verified hospital asks.</b> Only hospitals and blood banks verified by Urban Health can send a request to donors. A family that needs blood sends its request to one of them, and the hospital confirms the need first, so there is never a public marketplace for blood.</li>"
             "<li><b>Matching donors nearby are told.</b> Donors whose group can give to the patient, who live within the distance the hospital sets and who are eligible to donate again, get a notice.</li>"
             "<li><b>You offer, the hospital accepts.</b> Nothing about you is shared until the hospital accepts your offer. Then they see your name and phone, and you see the ward and contact.</li></ol>"),
            ("Only when you are eligible", "<p>The app keeps the date you last donated and only asks you again once the usual gap has passed: 90 days for men and 120 days for women. "
             "The blood bank checks your eligibility again on the day.</p>"),
            ("Your location, only on the way", "<p>After the hospital accepts, you can share your position while you travel, so they know when you will arrive. It stops when you get there.</p>"),
            ("Organ donation", "<p>Urban Health never asks for organs. To pledge organ donation, use the official NOTTO registry.</p>"),
        ],
        "faq": [
            ("Will strangers get my phone number?", "No. Your number is shared only with a verified hospital or blood bank, and only after you offer and they accept."),
            ("Can I ask for blood for a family member?", "Yes. In the app, choose a verified hospital or blood bank near you and send them the request. They confirm the need and then ask registered donors nearby. Please call them too."),
            ("Can I switch it off?", "Yes, at any time, in your Medical ID."),
        ],
        "related": ["/emergency-sos-app", "/family-health-records", "/clinic-queue-management"],
    },
    "/clinic-queue-management": {
        "nav": "Clinic queue and tokens",
        "title": "Clinic Token and Queue Management System | Urban Health",
        "desc": "Run your clinic's OP queue on Urban Health: tokens, a hall TV display, a check-in kiosk, OP booking and staff logins. For clinics in Chennai and across India.",
        "kicker": "For clinics and hospitals",
        "h1": "A calmer waiting room, with tokens that run themselves",
        "lead": "Urban Health gives your front desk one screen for the OP queue: patients book or walk in, get a token, see their turn coming on the hall TV and on their phone, and your doctors see who is next.",
        "sections": [
            ("Everything the OP desk needs", "<ul><li><b>Tokens</b> for booked and walk-in patients, in one queue, with priority for those who need it.</li>"
             "<li><b>Hall TV</b>: open one link on the waiting-room television, set it up once and leave it.</li>"
             "<li><b>Check-in kiosk</b> at the entrance: patients scan their pass and get a token, in English, Tamil, Telugu or Hindi.</li>"
             "<li><b>OP booking</b>: patients pick a time in the Urban Health app, and you set the rules for each doctor.</li>"
             "<li><b>Doctor console</b>: the doctor sees who is next and calls them in.</li>"
             "<li><b>Staff logins</b> with their own roles.</li></ul>"),
            ("Patients know when to come in", "<p>A patient whose turn is close is told on their phone, so the waiting room is less crowded and fewer people miss their turn. "
             "Only the token number is sent; no clinic, doctor or test name appears on a lock screen.</p>"),
            ("Built for Indian clinics", "<p>Made in Chennai for clinics and hospitals across India: walk-ins and bookings together, more than one doctor, and patients who speak different languages.</p>"),
            ("Plans", "<p>See the current plans and the launch offer on the <a href=\"/#partners\">partner pricing</a> section. Families always use Urban Health free.</p>"),
        ],
        "faq": [
            ("Do patients need the app to get a token?", "No. Walk-in patients get a token at the front desk. Patients who use the app can also book ahead, check in at the kiosk with their pass and follow their turn on their phone."),
            ("What do I need to set up the hall TV?", "A television or screen with a browser. Open the link from your partner portal once; it keeps running."),
            ("Can I try it first?", "Yes. You can start free from the partner page and set up your clinic in a few minutes."),
        ],
        "related": ["/for-partners", "/hospital-opd-software", "/lab-management-software"],
        "cta": ("Start free", "/partner#start", "Partner sign-in", "/partner"),
    },
    # ---- for partners: what owners search for when they look for software to run and grow their business ----------
    "/for-partners": {
        "nav": "For labs, pharmacies and hospitals",
        "title": "Software for Labs, Pharmacies and Hospitals | Urban Health",
        "desc": "Run your lab, pharmacy, clinic or hospital on Urban Health and reach families nearby who book tests, order medicines and book OP visits in the app.",
        "kicker": "For partners",
        "h1": "Run your counter on Urban Health, and reach the families around you",
        "lead": "Urban Health is the software diagnostic labs, medical shops, clinics and hospitals use every day, and the app families nearby use to book tests, order medicines and book doctor visits. One sign-up gives you both.",
        "sections": [
            ("Who it is for", "<ul><li><b>Diagnostic labs</b>: walk-in registration, result entry, quality control, signed reports and home sample collection. <a href=\"/lab-management-software\">Lab software</a>.</li>"
             "<li><b>Pharmacies and medical shops</b>: counter billing, batch-wise stock, GST and online orders from nearby families. <a href=\"/pharmacy-billing-software\">Pharmacy software</a>.</li>"
             "<li><b>Clinics and hospitals</b>: OP tokens, booking, the front desk, prescriptions and follow-ups. <a href=\"/hospital-opd-software\">Hospital and OPD software</a>.</li></ul>"),
            ("How families find you", "<p>Families use Urban Health free to keep their reports, medicines and visits in one place. When they need a test, a refill or a doctor, "
             "the app shows verified partners near them. You receive the booking or order on your desk, and the family follows it in their app until it is done.</p>"),
            ("Getting started", "<ol><li>Sign up on the partner page with your mobile number.</li>"
             "<li>Add your details, photos of your premises taken on the spot with your location, and your licence (drug licence, NABL or clinical establishment registration) and GSTIN.</li>"
             "<li>Add your prices and invite your team; each person signs in with their own role.</li>"
             "<li>Add your bank account for payouts. Once our team has checked everything, families nearby can find you.</li></ol>"),
            ("How you are paid", "<p>Money families pay online for your orders, tests and visits is settled to your bank account, less the agreed commission. "
             "What you collect at your own counter stays with you. Every order and payout is listed in your portal, with a statement you can download.</p>"),
            ("Plans", "<p>You can be listed for free and pay a small commission only on the orders the app brings you, or subscribe to run your whole counter on Urban Health. "
             "See current prices and the launch offer in <a href=\"/#partners\">partner pricing</a>. Families always use Urban Health free.</p>"),
        ],
        "faq": [
            ("What does it cost to join?", "Joining and being listed is free. You pay a small commission only on orders that come through the app, or a monthly plan if you also run your counter on the software. See the partner pricing section for the current plans."),
            ("What do I need to sign up?", "Your business details, a few photos of your premises taken on the spot, your licence number and its valid-until date, your GSTIN and a bank account for payouts."),
            ("How long does it take to go live?", "You can fill everything in from your phone in one sitting. Our team checks the details and photos, and you go live once they are verified."),
            ("Which cities?", "Urban Health is starting in Chennai and is open to partners across India."),
        ],
        "related": ["/lab-management-software", "/pharmacy-billing-software", "/hospital-opd-software"],
        "cta": ("Join as a partner", "/partner#start", "Partner sign-in", "/partner"),
    },
    "/lab-management-software": {
        "nav": "Lab management software",
        "title": "Lab Management Software (LIMS) for Labs | Urban Health",
        "desc": "Walk-in registration, results against your own ranges, critical alerts, Westgard QC, signed reports, home collection, plus bookings from families nearby.",
        "kicker": "For diagnostic labs",
        "h1": "Lab software that runs your bench, and brings you patients",
        "lead": "Register walk-ins, label samples, enter results against your own reference ranges, hold anything that fails quality control, and send signed reports straight to the family's app, where they are explained in plain words.",
        "sections": [
            ("At the lab desk", "<ul><li><b>Walk-in registration</b> with sample labels.</li>"
             "<li><b>Result entry against your own ranges</b>: you save the reference ranges printed on your kits; common adult values are offered only as a starting point to check.</li>"
             "<li><b>Critical values</b> must reach the referring doctor before the report can be signed.</li>"
             "<li><b>Daily quality control</b> with Westgard rules on each control level. While an analyte's latest control is rejected, its patient results are held.</li>"
             "<li><b>Pathologist sign-off</b> before any report is released.</li></ul>"),
            ("Bookings from the app", "<p>Families book tests and home sample collection in the Urban Health app. The booking arrives on your desk, you assign a technician, "
             "and the family can see who is coming and call them from the app. A doctor's test orders from a clinic on Urban Health can reach you the same way.</p>"),
            ("Reports families can read", "<p>Your signed report goes into the family's record. They see each value against your range, placed on the organ it belongs to, "
             "and compared with their earlier reports, so they come back to you for the repeat test.</p>"),
            ("Plans", "<p>Start free and pay only a small commission on the bookings the app brings you, or subscribe to run your whole lab desk on Urban Health. "
             "See <a href=\"/#partners\">partner pricing</a>.</p>"),
        ],
        "faq": [
            ("Does it use my lab's own reference ranges?", "Yes. You save the ranges for your kits and instruments. Default adult values are shown only as starting values until you save your own."),
            ("Can the family see the report before it is signed?", "No. A report reaches the family only after it is signed, and a critical value must be passed on to the doctor first."),
            ("Do you handle home sample collection?", "Yes. Home collection bookings come to your desk, you assign a technician, and the family follows the visit in the app."),
            ("What do I need to join?", "Your NABL or registration number with its valid-until date, GSTIN, photos of your lab and a bank account for payouts."),
        ],
        "related": ["/for-partners", "/lab-report-explained", "/hospital-opd-software"],
        "cta": ("Join as a lab", "/partner#start", "Partner sign-in", "/partner"),
    },
    "/pharmacy-billing-software": {
        "nav": "Pharmacy billing software",
        "title": "Pharmacy Billing Software & Online Orders | Urban Health",
        "desc": "Counter bills, batch-wise stock, supplier invoices, expiry returns, Schedule H1 register and GST draft, plus medicine orders from families nearby.",
        "kicker": "For pharmacies and medical shops",
        "h1": "Billing and stock for your medical shop, with online orders from your area",
        "lead": "Bill at the counter, keep stock batch by batch, record supplier invoices and expiry returns, and receive medicine orders from families nearby who already keep their prescriptions in Urban Health.",
        "sections": [
            ("At the counter", "<ul><li><b>Counter bills</b> at MRP, with discounts, and GST worked out line by line at each medicine's own rate.</li>"
             "<li><b>Stock per batch</b>, with the oldest expiry sold first.</li>"
             "<li><b>Supplier invoices</b> and what you still owe each supplier.</li>"
             "<li><b>Expiry returns</b> and the <b>Schedule H1 register</b>.</li>"
             "<li><b>The month's GST draft</b> and a morning summary for the owner, all from your own bills and invoices.</li></ul>"),
            ("Sell medicines online, without a website", "<p>Families order medicines in the Urban Health app, often straight from a prescription already in their record. "
             "Orders go to the nearest verified pharmacy first. You check the prescription, pack and bill the order, and hand it to your rider or ours. "
             "The family sees each step in the app, and \"time to refill\" reminders bring them back to you.</p>"),
            ("Your licence, your invoice", "<p>You sell under your own drug licence and issue the tax invoice under your own GSTIN. Urban Health does not stock or sell medicines itself.</p>"),
            ("Plans", "<p>List your shop free and pay a small commission only on app orders, or subscribe to run billing and stock on Urban Health. "
             "See <a href=\"/#partners\">partner pricing</a>.</p>"),
        ],
        "faq": [
            ("Do I need my own website or delivery staff?", "No. Orders come through the Urban Health app. You can deliver with your own rider, or Urban Health can pick up the sealed, billed bag."),
            ("How are prescription medicines handled?", "You check the prescription before packing. You can decline to dispense, and the family is told why."),
            ("Does it handle GST?", "Yes. GST is worked out from what the customer paid, line by line at each medicine's rate, and the month's GST draft is built from your own bills."),
            ("What do I need to join?", "Your drug licence number with its valid-until date, GSTIN, photos of your shop and a bank account for payouts."),
        ],
        "related": ["/for-partners", "/medicine-reminder-app", "/lab-management-software"],
        "cta": ("Join as a pharmacy", "/partner#start", "Partner sign-in", "/partner"),
    },
    "/hospital-opd-software": {
        "nav": "Hospital and OPD software",
        "title": "Hospital OPD Software: Booking and Tokens | Urban Health",
        "desc": "One front-desk screen for every doctor's queue, OP booking from the app, staff PIN sign-in, hall TV, prescriptions, follow-ups and payments.",
        "kicker": "For clinics and hospitals",
        "h1": "Your OPD front desk on one screen, from booking to follow-up",
        "lead": "Patients book a real slot in the Urban Health app or walk in. Your front desk sees every doctor's queue at once, doctors write prescriptions on their own screen, and follow-ups and payments are tracked without paper.",
        "sections": [
            ("The front desk", "<ul><li><b>Every doctor's queue at once</b>, with check-in for the day's appointments.</li>"
             "<li><b>Staff PIN sign-in</b> on PCs the owner has approved, so a shared desk PC is never left signed in as someone else. Every sign-in is logged.</li>"
             "<li><b>Doctors' timings and leave days</b>; bookings follow them, and a share of each session stays free for walk-ins.</li>"
             "<li><b>Hall TV and check-in kiosk</b>, in English, Tamil, Telugu and Hindi. <a href=\"/clinic-queue-management\">More on tokens and the queue</a>.</li></ul>"),
            ("OP booking from the app", "<p>Families book a free slot from the doctor's own timings and get a pass with a QR code to check in. Bookings made in the app are paid online and settled to you. "
             "If a doctor is on leave, the desk can move those patients to another doctor, and families who would rather not are refunded in full.</p>"),
            ("Doctors and follow-ups", "<ul><li><b>Doctor console</b> to call the next patient, see vitals taken at the desk and write the prescription.</li>"
             "<li><b>Follow-ups</b> worked out from the prescription's next-visit date, with reminders the desk can send.</li>"
             "<li><b>Video visits</b> for follow-ups that do not need the patient in the room.</li>"
             "<li><b>Cashless claims</b>: track which papers are in for each claim.</li></ul>"),
            ("Payments at the desk", "<p>Walk-ins pay at your counter by cash, UPI or card, and the desk marks how each visit was paid. Where it is switched on, the patient can also scan the Urban Health QR. "
             "The morning summary shows what was collected and what is still due.</p>"),
            ("Plans", "<p>See hospital plans and the launch offer in <a href=\"/#partners\">partner pricing</a>. Families always use Urban Health free.</p>"),
        ],
        "faq": [
            ("Can walk-in patients still come?", "Yes. A share of each session stays free for walk-ins, and walk-ins and app bookings share one queue."),
            ("How do several staff share one desk PC?", "The owner approves the PC once. After that each person picks their own tile and types a 6-digit PIN; five wrong tries lock it for 15 minutes."),
            ("Do patients need the app?", "No. Walk-ins get a token at the desk. Patients with the app can book ahead, check in with their pass and follow their turn on their phone."),
            ("What do I need to join?", "Your clinical establishment registration with its valid-until date, GSTIN, photos of your premises and a bank account for payouts."),
        ],
        "related": ["/clinic-queue-management", "/for-partners", "/lab-management-software"],
        "cta": ("Join as a hospital", "/partner#start", "Partner sign-in", "/partner"),
    },
}

CSS = """*{box-sizing:border-box}@font-face{font-family:Inter;src:url(/a/inter.3100e775.woff2) format('woff2');font-weight:100 900;font-display:swap}
@font-face{font-family:"Inter Tight";src:url(/a/intertight.77fefe8c.woff2) format('woff2');font-weight:100 900;font-display:swap}
body{margin:0;font:17px/1.6 Inter,Noto Sans Tamil,ui-sans-serif,system-ui,sans-serif;color:#0B1220;background:#F3F5F9;-webkit-font-smoothing:antialiased}
a{color:#1D4FB8}.w{max-width:1040px;margin:0 auto;padding:0 20px}
nav{display:flex;align-items:center;gap:18px;padding:14px 0}nav .lg{display:block;line-height:0}nav .g{margin-left:auto}
h1,h2,h3{font-family:"Inter Tight",Inter,ui-sans-serif,system-ui,sans-serif;letter-spacing:-.02em;line-height:1.15}
.btn{display:inline-block;background:linear-gradient(#2E6BF0,#1A4FC4);color:#fff;border-radius:14px;padding:12px 20px;font-weight:600;text-decoration:none}
.btn.s{background:#fff;color:#0B1220;box-shadow:0 0 0 1px #E6E9EF}
.crumb{font-size:13.5px;color:#646D7E;margin:8px 0 0}.crumb a{color:#646D7E}
.hero{padding:34px 0 26px}.k{display:inline-block;font-size:13px;font-weight:600;color:#1D4FB8;background:#E8EFFD;border-radius:99px;padding:4px 11px}
h1{font-size:44px;margin:14px 0 12px;max-width:820px}.lead{font-size:19.5px;color:#3D4654;max-width:760px;margin:0 0 22px}.cta{display:flex;flex-wrap:wrap;gap:10px}
.card{background:#fff;border-radius:24px;padding:26px 28px;margin:0 0 16px;box-shadow:0 1px 2px rgba(11,18,32,.04)}
.card h2{font-size:25px;margin:0 0 8px}.card p{margin:8px 0;color:#3D4654}.card ul,.card ol{margin:8px 0;padding-left:22px;color:#3D4654}.card li{margin:5px 0}.card li b{color:#0B1220}
.faq details{border-top:1px solid #EDEDF0;padding:12px 0}.faq details:first-of-type{border:0}.faq summary{font-weight:600;cursor:pointer}.faq p{margin:8px 0 0}
.rel{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px;margin:8px 0 0}.rel a{display:block;background:#F3F5F9;border-radius:14px;padding:14px 16px;font-weight:600;text-decoration:none;color:#0B1220}
.note{font-size:14px;color:#646D7E}
footer{color:#646D7E;font-size:13.5px;padding:24px 0 40px;margin-top:16px;border-top:1px solid #E6E9EF}footer a{color:#3D4654;margin-right:14px;display:inline-block;padding:4px 0}footer p{margin:10px 0}
@media(max-width:700px){h1{font-size:33px}.lead{font-size:17.5px}.card{padding:20px}.card h2{font-size:21px}nav .g{padding:10px 15px}}"""

LOGO = '<img src="/brand/svg/user-logo.svg" alt="Urban Health" width="150" height="29">'


def _ld(obj) -> str:
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def feature_links(exclude: str = "") -> str:
    return "".join(f'<a href="{p}">{E(PAGES[p]["nav"])}</a>' for p in PAGES if p != exclude)


def render(path: str, origin: str) -> str:
    p = PAGES[path]
    url = origin + path
    cta = p.get("cta") or ("Get started free", SIGNUP, "Sign in", "/app")
    sections = "".join(f'<section class="card"><h2>{E(h)}</h2>{body}</section>' for h, body in p["sections"])
    faq = "".join(f"<details><summary>{E(q)}</summary><p>{E(a)}</p></details>" for q, a in p["faq"])
    names = {**{k: v["nav"] for k, v in PAGES.items()}, "/hospital-bag": "Hospital bag shop"}
    rel = "".join(f'<a href="{x}">{E(names[x])} →</a>' for x in p["related"])
    graph = [
        {"@type": "WebPage", "@id": url + "#page", "url": url, "name": p["title"], "description": p["desc"], "inLanguage": "en-IN",
         "isPartOf": {"@id": origin + "/#site"}, "publisher": {"@id": origin + "/#org"}, "dateModified": page_updated(path),
         "breadcrumb": {"@id": url + "#crumbs"}},
        {"@type": "BreadcrumbList", "@id": url + "#crumbs", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Urban Health", "item": origin + "/"},
            {"@type": "ListItem", "position": 2, "name": p["nav"], "item": url}]},
        {"@type": "FAQPage", "@id": url + "#faq", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in p["faq"]]},
    ]
    og_img = origin + "/s/img/og.png"
    return f"""<!doctype html><html lang="en-IN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{E(p["title"])}</title><meta name="description" content="{E(p["desc"])}"><link rel="canonical" href="{E(url)}">
<meta name="theme-color" content="#F3F5F9">{ICON_LINKS}
<link rel="preload" href="/a/inter.3100e775.woff2" as="font" type="font/woff2" crossorigin>
<meta property="og:type" content="website"><meta property="og:site_name" content="Urban Health"><meta property="og:locale" content="en_IN"><meta property="og:url" content="{E(url)}">
<meta property="og:title" content="{E(p["title"])}"><meta property="og:description" content="{E(p["desc"])}"><meta property="og:image" content="{E(og_img)}">
<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta property="og:image:alt" content="Urban Health: your family's health, in one secure place.">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{E(p["title"])}"><meta name="twitter:description" content="{E(p["desc"])}"><meta name="twitter:image" content="{E(og_img)}">
<style>{CSS}</style>{_ld({"@context": "https://schema.org", "@graph": graph})}</head>
<body><div class="w"><nav><a class="lg" href="/" aria-label="Urban Health home">{LOGO}</a><a class="btn g" href="/app">Open the app</a></nav>
<div class="crumb"><a href="/">Urban Health</a> › {E(p["nav"])}</div>
<header class="hero"><span class="k">{E(p["kicker"])}</span><h1>{E(p["h1"])}</h1><p class="lead">{E(p["lead"])}</p>
<div class="cta"><a class="btn" href="{E(cta[1])}">{E(cta[0])}</a><a class="btn s" href="{E(cta[3])}">{E(cta[2])}</a></div></header>
<main>{sections}<section class="card faq"><h2>Questions</h2>{faq}</section>
<section class="card"><h2>More from Urban Health</h2><div class="rel">{rel}</div></section></main>
<footer><p>Urban Health helps you understand and organise health information. It does not diagnose and does not replace a doctor's advice, diagnosis or treatment. In an emergency, call <a href="tel:112" style="margin:0">112</a>, or <a href="tel:108" style="margin:0">108</a> for an ambulance.</p>
<p>{feature_links(path)}</p><p><a href="/">Home</a><a href="/hospital-bag">Hospital bag</a><a href="/privacy">Privacy</a><a href="/terms">Terms</a><a href="mailto:support@urbanhealth.in">support@urbanhealth.in</a></p>
<p>© 2026 Urban Health · Chennai, Tamil Nadu, India · Records stored in India</p></footer></div></body></html>"""


_CACHE: dict[tuple[str, str], str] = {}


def _bind(path: str):
    def page(request: Request):
        from server import _origin  # the canonical address, once configured
        origin = _origin(request)
        key = (path, origin)
        if key not in _CACHE:
            _CACHE[key] = render(path, origin)
        return HTMLResponse(_CACHE[key], headers={"Cache-Control": "public, max-age=3600"})
    r.add_api_route(path, page, methods=["GET", "HEAD"], response_class=HTMLResponse, include_in_schema=False)


for _p in PAGES:
    _bind(_p)
