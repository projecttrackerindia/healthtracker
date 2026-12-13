#!/usr/bin/env bash
# Put the launch keys into Secret Manager and restart the app, from Cloud Shell. Safe to run again.
#
#   bash deploy/vm/set-keys.sh                 # checks every key and asks only for what is missing
#   bash deploy/vm/set-keys.sh status          # which keys exist (names only, never values)
#   bash deploy/vm/set-keys.sh razorpay        # online payments (key id, key secret, webhook secret)
#   bash deploy/vm/set-keys.sh vapid           # phone notifications (generated here, nothing to paste)
#   bash deploy/vm/set-keys.sh maps            # Google Maps browser key (live tracking, SOS map)
#   bash deploy/vm/set-keys.sh mail            # send email as Urban Health <support@urbanhealth.in>
#   bash deploy/vm/set-keys.sh firebase        # mobile number sign-in codes via Firebase
#   bash deploy/vm/set-keys.sh google          # "Continue with Google" sign-in button
#   bash deploy/vm/set-keys.sh msg91           # SOS SMS without a tap (after DLT registration)
#   bash deploy/vm/set-keys.sh whatsapp        # WhatsApp: access key, number, SOS and login-code templates
#   bash deploy/vm/set-keys.sh datakey         # checks DATA_KEY exists; creates it only if it never existed
#
# Keys are never printed, never written to the repo, and never sent anywhere but Secret Manager.
set -euo pipefail
cd "$(dirname "$0")"
source ./config.sh
gcloud config set project "$PROJECT_ID" >/dev/null

has()  { gcloud secrets versions access latest --secret="$1" >/dev/null 2>&1; }
put()  {   # put NAME VALUE
  gcloud secrets describe "$1" >/dev/null 2>&1 || gcloud secrets create "$1" --replication-policy=automatic >/dev/null
  printf '%s' "$2" | gcloud secrets versions add "$1" --data-file=- >/dev/null
  gcloud secrets add-iam-policy-binding "$1" --member="serviceAccount:$VM_SA" --role=roles/secretmanager.secretAccessor >/dev/null 2>&1 || true
  echo "  ✓ $1 saved"
}
# a pasted key often brings a stray space, tab or line break with it (and terminals can add bracketed-paste
# markers): keep only the visible characters, so "EAA…" with a trailing newline is still "EAA…" (13 Dec 2026)
ask()  { local v; read -r -s -p "  $1: " v; echo >&2; v=$(printf '%s' "$v" | tr -d '[:space:]' | sed 's/\x1b\[20[01]~//g'); printf '%s' "$v"; }
CHANGED=0

vapid() {
  echo "Phone notifications (Web Push)"
  if has VAPID_PRIVATE_KEY; then echo "  ✓ VAPID_PRIVATE_KEY already set — keeping it (changing it would silence every phone already subscribed)"; return; fi
  python3 -c "import cryptography" 2>/dev/null || pip3 install --quiet --user cryptography
  key=$(python3 - <<'PY'
import base64
from cryptography.hazmat.primitives.asymmetric import ec
k = ec.generate_private_key(ec.SECP256R1())
print(base64.urlsafe_b64encode(k.private_numbers().private_value.to_bytes(32, "big")).decode().rstrip("="))
PY
)
  put VAPID_PRIVATE_KEY "$key"
  has VAPID_SUBJECT || put VAPID_SUBJECT "mailto:support@urbanhealth.in"
  CHANGED=1
}

maps() {
  echo "Google Maps (browser key)"
  echo "  Create it in Console → Google Maps Platform → Keys. Enable Maps JavaScript API."
  echo "  Restrict it: Application = Websites, https://urbanhealth.in/* and https://www.urbanhealth.in/*"
  if has GOOGLE_MAPS_KEY; then read -r -p "  GOOGLE_MAPS_KEY is set. Replace it? [y/N] " a; [[ "$a" == [yY] ]] || return; fi
  v=$(ask "Paste the key (hidden)"); [[ -n "$v" ]] || { echo "  skipped"; return; }
  [[ "$v" == AIza* ]] || { echo "  that does not look like a Google API key (starts with AIza) — skipped"; return; }
  put GOOGLE_MAPS_KEY "$v"; CHANGED=1
}

mail() {
  echo "Email sender (sign-in codes, receipts, reports): send as Urban Health from support@urbanhealth.in"
  echo "  1. Sign in to https://myaccount.google.com as support@urbanhealth.in (2-Step Verification is on)."
  echo "  2. Security → App passwords → create one named 'Urban Health server'. Google shows 16 letters once."
  if has SMTP_PASS; then read -r -p "  A mail password is already set (it may be the old Project Tracker mailbox). Replace it? [y/N] " a; [[ "$a" == [yY] ]] || return; fi
  v=$(ask "Paste the 16-letter app password (hidden)"); v="${v// /}"; [[ ${#v} -eq 16 ]] || { echo "  that is not 16 letters — skipped"; return; }
  put SMTP_HOST "smtp.gmail.com"; put SMTP_PORT "587"; put SMTP_USER "support@urbanhealth.in"; put SMTP_PASS "$v"
  put MAIL_FROM "Urban Health <support@urbanhealth.in>"; CHANGED=1
  echo "  After this, revoke the old Project Tracker app password at myaccount.google.com (as support@projecttracker.in)."
}

firebase() {
  echo "Mobile sign-in codes (Firebase Phone Authentication, project ${FIREBASE_PROJECT:-central-weft-511003-c1-a16ed})"
  echo "  Firebase console → Project settings → Your apps → Web app config. Also: Authentication → Sign-in method → Phone = on,"
  echo "  and Authentication → Settings → Authorized domains: urbanhealth.in"
  for n in FIREBASE_WEB_API_KEY FIREBASE_PROJECT_ID FIREBASE_APP_ID; do
    if has "$n"; then echo "  ✓ $n already set"; continue; fi
    v=$(ask "$n"); [[ -n "$v" ]] && { put "$n" "$v"; CHANGED=1; } || echo "  skipped $n"
  done
  echo "  (Firebase becomes the SMS channel automatically once FIREBASE_WEB_API_KEY is set, unless MSG91 keys are added later.)"
}

msg91() {
  echo "SOS text messages that leave without a tap (MSG91, after DLT registration)"
  echo "  1. Register your entity and a header (e.g. URBHLT) on a DLT portal (Jio, Vodafone Idea, Airtel). Takes a few days."
  echo "  2. Register the SOS template there, then in MSG91 → Flows create a flow using it and note its Flow ID."
  echo "  Note: once MSG91_AUTH_KEY and MSG91_TEMPLATE_ID are set, sign-in codes also go by MSG91 instead of Firebase."
  for n in MSG91_AUTH_KEY MSG91_SOS_FLOW_ID MSG91_TEMPLATE_ID; do
    if has "$n"; then echo "  ✓ $n already set"; continue; fi
    v=$(ask "$n (Enter to skip)"); [[ -n "$v" ]] && { put "$n" "$v"; CHANGED=1; } || echo "  skipped $n"
  done
}

whatsapp() {
  echo "WhatsApp through Meta (Urban Health: +91 93636 53713)"
  echo "  The access key: business.facebook.com → Settings → System users → (your system user) → Generate token,"
  echo "  app Urban Health, never expires, permissions whatsapp_business_messaging + whatsapp_business_management."
  echo "  Turn on login codes only once uh_code shows Active in WhatsApp Manager AND a payment method is added there."
  if has WA_TOKEN; then echo "  ✓ WA_TOKEN already set"; else
    v=$(ask "WA_TOKEN (paste; hidden; Enter to skip)")
    if [[ -z "$v" ]]; then echo "  skipped WA_TOKEN"; elif [[ "$v" != EAA* ]]; then echo "  that does not look like a Meta access token (they start with EAA; this was ${#v} characters starting \"${v:0:3}\") — skipped. In Meta, click Copy beside the token and paste again."; else put WA_TOKEN "$v"; CHANGED=1; fi
  fi
  for kv in WA_PHONE_ID=1427696957101299 WA_TEMPLATE_SOS=uh_sos; do
    n=${kv%%=*}; has "$n" && { echo "  ✓ $n already set"; continue; }; put "$n" "${kv#*=}"; CHANGED=1
  done
  if has WA_TEMPLATE_OTP; then echo "  ✓ WA_TEMPLATE_OTP already set (login codes go by WhatsApp)"; else
    read -r -p "  Is uh_code Active and a payment method added, so login codes can go by WhatsApp now? [y/N] " a
    [[ "$a" == [yY] ]] && { put WA_TEMPLATE_OTP uh_code; CHANGED=1; } || echo "  login codes stay off for now; run this again later"
  fi
  # updates for people who opted in: each only once its template shows Active in WhatsApp Manager
  for kv in WA_TEMPLATE_MED=uh_med_reminder WA_TEMPLATE_REPORT=uh_report_ready WA_TEMPLATE_ORDER=uh_order_update \
            WA_TEMPLATE_QUEUE=uh_queue_update WA_TEMPLATE_VISIT=uh_visit_update WA_TEMPLATE_REFILL=uh_refill \
            WA_TEMPLATE_FAMILY=uh_family_alert WA_TEMPLATE_BLOOD=uh_blood_request; do
    n=${kv%%=*}; t=${kv#*=}
    if has "$n"; then echo "  ✓ $n already set ($t)"; continue; fi
    read -r -p "  Is $t Active in WhatsApp Manager? [y/N] " a
    [[ "$a" == [yY] ]] && { put "$n" "$t"; CHANGED=1; } || echo "  $t stays off for now"
  done
}

razorpay() {
  echo "Online payments (Razorpay): Dashboard → Account & Settings → API Keys, and Webhooks"
  for n in RAZORPAY_KEY_ID RAZORPAY_KEY_SECRET RAZORPAY_WEBHOOK_SECRET; do
    if has "$n"; then echo "  ✓ $n already set"; continue; fi
    v=$(ask "$n (hidden, Enter to skip)")
    [[ -z "$v" ]] && { echo "  skipped $n"; continue; }
    [[ "$n" == RAZORPAY_KEY_ID && "$v" != rzp_* ]] && { echo "  that does not look like a Razorpay key id (starts with rzp_) — skipped"; continue; }
    put "$n" "$v"; CHANGED=1
  done
  echo "  Webhook URL for the Razorpay dashboard: https://urbanhealth.in/api/v1/pay/online/webhook (events: payment.captured, order.paid)"
}

status() {   # names only, never values
  for n in RAZORPAY_KEY_ID RAZORPAY_KEY_SECRET RAZORPAY_WEBHOOK_SECRET MSG91_AUTH_KEY RESEND_API_KEY ANTHROPIC_API_KEY VAPID_PRIVATE_KEY GOOGLE_MAPS_KEY GRIEVANCE_NAME GRIEVANCE_EMAIL ALERT_EMAIL; do
    if has "$n"; then echo "  ✓ $n"; else echo "  ✗ $n"; fi
  done
}

google() {
  echo "Sign in with Google"
  echo "  Console → APIs & Services → Credentials → Create credentials → OAuth client ID → Web application."
  echo "  Authorised JavaScript origins: https://urbanhealth.in and https://www.urbanhealth.in (no redirect URIs needed)."
  echo "  OAuth consent screen: app name Urban Health, your logo, support email, and the privacy/terms links."
  if has GOOGLE_CLIENT_ID; then echo "  ✓ GOOGLE_CLIENT_ID already set"; return; fi
  read -r -p "  Paste the Client ID (ends with .apps.googleusercontent.com): " v
  [[ "$v" == *.apps.googleusercontent.com ]] || { echo "  that does not look like a Google client ID — skipped"; return; }
  put GOOGLE_CLIENT_ID "$v"; CHANGED=1
}

datakey() {
  echo "Health data encryption key"
  if has DATA_KEY; then echo "  ✓ DATA_KEY is set. Never change it: records encrypted with it could not be read again."; return; fi
  echo "  DATA_KEY is NOT set. The app is encrypting with a key derived from SECRET_KEY."
  echo "  If families already have data, do not add DATA_KEY now — ask before changing encryption on live data."
  read -r -p "  Is the database still empty of real families? Create DATA_KEY now? [y/N] " a
  [[ "$a" == [yY] ]] || return
  put DATA_KEY "$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')"; CHANGED=1
}

case "${1:-all}" in
  vapid) vapid ;; maps) maps ;; mail) mail ;; razorpay) razorpay ;; status) status ;; firebase) firebase ;; google) google ;; msg91) msg91 ;; whatsapp) whatsapp ;; datakey) datakey ;;
  all) datakey; vapid; maps; firebase; google ;;
  *) echo "usage: $0 [status|razorpay|vapid|maps|mail|firebase|google|msg91|whatsapp|datakey]"; exit 2 ;;
esac

if [[ "$CHANGED" == 1 ]]; then
  echo "Restarting the app on $VM so it picks the keys up…"
  gcloud compute ssh "$VM" --zone "$ZONE" --quiet --command "sudo systemctl restart urbanhealth" && echo "  ✓ restarted"
  echo "Check: curl -s https://urbanhealth.in/api/v1/config | grep -o '\"maps\":{[^}]*' ; and Settings → Notifications in the app."
else
  echo "Nothing changed."
fi
