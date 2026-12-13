#!/usr/bin/env bash
# Google Maps keys for Urban Health, inside the Urban Health project (billed to the Urban Health account).
# Run in Cloud Shell:
#   bash <(curl -fsSL https://raw.githubusercontent.com/projecttrackerindia/healthtracker/main/deploy/vm/maps-keys.sh)
#
# Creates (once) two restricted keys and stores them in Secret Manager without printing them:
#   uh-maps-browser  the map in the browser: only urbanhealth.in pages, only the Maps JavaScript API
#   uh-maps-server   address search, nearby places and road routes from the server: only the VM's address,
#                    only the Geocoding, Places and Routes APIs
# Then reloads the app so it uses them. Run again at any time: existing keys are reused.
#
# ROTATE_SERVER=1 makes a fresh server key (same restrictions), stores it, reloads the app, checks the site is up,
# and only then deletes the old server key. The key string is never printed.
set -euo pipefail
P="${NEW_PROJECT:-valid-perigee-514407-v9}"
A="${NEW_ACCOUNT:-support@urbanhealth.in}"
ZONE="${ZONE:-asia-south1-a}"; REGION="${REGION:-asia-south1}"; VM="${VM:-urbanhealth}"
g() { gcloud --account="$A" --project="$P" --quiet "$@"; }
ok() { printf '   \033[32m✓\033[0m %s\n' "$*"; }

echo "== APIs"
g services enable apikeys.googleapis.com secretmanager.googleapis.com maps-backend.googleapis.com \
  geocoding-backend.googleapis.com places.googleapis.com routes.googleapis.com >/dev/null
ok "Maps JavaScript, Geocoding, Places, Routes on"

IP=$(g compute addresses describe urbanhealth-ip --region "$REGION" --format='value(address)')
[ -n "$IP" ] || { echo "no VM address"; exit 1; }

key() {  # key DISPLAY_NAME -> resource name, or empty
  g services api-keys list --filter="displayName=$1" --format='value(name)' | head -1
}
store() {  # store KEY_RESOURCE SECRET_NAME   (the key string goes from gcloud to Secret Manager, never to the screen)
  g secrets describe "$2" >/dev/null 2>&1 || g secrets create "$2" --replication-policy=automatic >/dev/null
  g services api-keys get-key-string "$1" --format='value(keyString)' | tr -d '\n' | g secrets versions add "$2" --data-file=- >/dev/null
}

echo "== Browser key"
B=$(key uh-maps-browser)
if [ -z "$B" ]; then
  g services api-keys create --display-name=uh-maps-browser \
    --allowed-referrers='https://urbanhealth.in/*,https://www.urbanhealth.in/*' \
    --api-target=service=maps-backend.googleapis.com >/dev/null 2>&1
  B=$(key uh-maps-browser)
fi
store "$B" GOOGLE_MAPS_KEY
ok "uh-maps-browser stored as GOOGLE_MAPS_KEY (urbanhealth.in only, Maps JavaScript API only)"

echo "== Server key"
if [ "${ROTATE_SERVER:-0}" = "1" ]; then
  OLD=$(g services api-keys list --filter="displayName~^uh-maps-server" --format='value(name)')
  NEWNAME="uh-maps-server-$(date +%Y%m%d%H%M)"
  g services api-keys create --display-name="$NEWNAME" --allowed-ips="$IP" \
    --api-target=service=geocoding-backend.googleapis.com \
    --api-target=service=places.googleapis.com \
    --api-target=service=routes.googleapis.com >/dev/null 2>&1
  S=$(key "$NEWNAME")
  [ -n "$S" ] || { echo "could not create the new server key"; exit 1; }
  store "$S" GOOGLE_MAPS_SERVER_KEY
  ok "new server key $NEWNAME stored as GOOGLE_MAPS_SERVER_KEY"
else
S=$(key uh-maps-server)
if [ -z "$S" ]; then
  g services api-keys create --display-name=uh-maps-server --allowed-ips="$IP" \
    --api-target=service=geocoding-backend.googleapis.com \
    --api-target=service=places.googleapis.com \
    --api-target=service=routes.googleapis.com >/dev/null 2>&1
  S=$(key uh-maps-server)
fi
store "$S" GOOGLE_MAPS_SERVER_KEY
ok "uh-maps-server stored as GOOGLE_MAPS_SERVER_KEY (only from $IP; Geocoding, Places, Routes)"
fi

echo "== Reload the app"
g compute ssh "$VM" --zone "$ZONE" --command 'sudo systemctl restart urbanhealth' >/dev/null   # the service reloads its settings on start
for i in $(seq 1 60); do curl -fsS --max-time 5 https://urbanhealth.in/api/health >/dev/null 2>&1 && break; sleep 3; done
curl -fsS --max-time 5 https://urbanhealth.in/api/health >/dev/null || { echo "site not answering; old server key kept"; exit 1; }
ok "app restarted with the new keys"
if [ "${ROTATE_SERVER:-0}" = "1" ] && [ -n "${OLD:-}" ]; then
  # Google refuses to delete a key used in the last 7 days; we never force it. Re-run after a week to finish.
  for k in $OLD; do g services api-keys delete "$k" >/dev/null 2>&1 && ok "old server key deleted" \
    || echo "   old server key kept: Google blocks deleting a key used in the last 7 days. Delete it after a week."; done
fi
echo
echo "== Done. Old keys in the Project Tracker project can now be deleted."
