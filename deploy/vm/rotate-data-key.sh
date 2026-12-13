#!/usr/bin/env bash
# Rotate the root key for health data at rest (DATA_KEY). Run in Cloud Shell as the Urban Health owner:
#   bash <(curl -fsSL https://raw.githubusercontent.com/projecttrackerindia/healthtracker/main/deploy/vm/rotate-data-key.sh)
#
# Safe by construction (see api/keyrotate.py):
#   1. Refuses unless the app reports every sealed value on today's key and none it cannot identify, so the key
#      that becomes "previous" is the only older key anything still needs.
#   2. Copies DATA_KEY to DATA_KEY_PREV, then adds a new random DATA_KEY. Key values go straight from openssl /
#      Secret Manager into Secret Manager; they are never printed.
#   3. Restarts the app and checks it answers. Reads try the new key, then the previous one.
#   4. The app re-encrypts everything onto the new key in the background (about 400 values an hour); run
#      `ROTATE_CHECK=1` with this script any time to see progress. Rotate again only when it says ready.
# Recommended every 90 days; the admin console shows the key's age.
set -euo pipefail
P="${PROJECT:-valid-perigee-514407-v9}"
A="${ACCOUNT:-support@urbanhealth.in}"
ZONE="${ZONE:-asia-south1-a}"; VM="${VM:-urbanhealth}"
g() { gcloud --account="$A" --project="$P" --quiet "$@"; }
ok() { printf '   \033[32m✓\033[0m %s\n' "$*"; }
st() { g compute ssh "$VM" --zone "$ZONE" --command 'sudo docker exec urbanhealth python -m api.keyrotate status' 2>/dev/null | tail -1; }

echo "== Checking every sealed value"
S=$(st); echo "   $S" | python3 -c "import json,sys;d=json.loads(sys.stdin.read());print('   checked',d['checked'],'· old',d['old'],'· unknown',d['unknown'],'· bucket old',d['bucketOld'],'· key age',d['keyAgeDays'],'days')"
READY=$(printf '%s' "$S" | python3 -c "import json,sys;print(json.loads(sys.stdin.read())['readyToRotate'])")
[ "${ROTATE_CHECK:-0}" = "1" ] && exit 0
if [ "$READY" != "True" ]; then
  echo "   Not ready: some values are still on an older key or could not be identified. Nothing was changed."
  echo "   The app re-encrypts them by itself every hour; check again later with ROTATE_CHECK=1."
  exit 1
fi

echo "== Rotating DATA_KEY"
g secrets describe DATA_KEY_PREV >/dev/null 2>&1 || g secrets create DATA_KEY_PREV --replication-policy=automatic >/dev/null
g secrets versions access latest --secret=DATA_KEY | g secrets versions add DATA_KEY_PREV --data-file=- >/dev/null
ok "current key kept as DATA_KEY_PREV"
openssl rand -hex 32 | tr -d '\n' | g secrets versions add DATA_KEY --data-file=- >/dev/null
ok "new random DATA_KEY added (never shown)"

echo "== Restarting the app"
g compute ssh "$VM" --zone "$ZONE" --command 'sudo systemctl restart urbanhealth' >/dev/null
for i in $(seq 1 60); do curl -fsS --max-time 5 https://urbanhealth.in/api/health >/dev/null 2>&1 && break; sleep 3; done
curl -fsS --max-time 5 https://urbanhealth.in/api/health >/dev/null || { echo "   The site is not answering. Both keys are in Secret Manager; nothing is lost. Check: sudo journalctl -u urbanhealth"; exit 1; }
ok "app is up on the new key; older values are re-encrypted in the background"
echo
echo "== Done. Check progress with ROTATE_CHECK=1; rotate again in about 90 days."
