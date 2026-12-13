#!/usr/bin/env bash
# Deploy without Cloud Shell: run this ON the VM, from the "SSH" button on the VM in the Google Cloud Console.
#
#   curl -fsSL https://raw.githubusercontent.com/projecttrackerindia/healthtracker/main/deploy/vm/vm-ship.sh | bash
#
# It downloads the latest commit of main from GitHub (the repo is public, so no credentials are needed), builds
# the image on this machine and hands it to release.sh, which switches over without downtime: the new build starts
# beside the old one first, Caddy uses it while the service restarts, and /api/health must report the new commit.
# The settings already on the box (env.yaml and secrets in Secret Manager) are kept; only the version is stamped.
# If the new build fails to come up, nothing is switched (or the previous image is put back).
set -euo pipefail
REPO="projecttrackerindia/healthtracker"
REF="${1:-main}"
# one ship at a time: the automatic deploy (autoship.sh) and a ship by hand share this lock
if [ -z "${AUTOSHIP:-}" ] && [ -w /opt/urbanhealth/autoship/lock ]; then
  exec 9>>/opt/urbanhealth/autoship/lock
  flock -n 9 || { echo "Another ship is running (automatic deploy). Wait a few minutes and try again."; exit 1; }
fi

SHA=$(curl -fsS "https://api.github.com/repos/$REPO/commits/$REF" | sed -n 's/^  "sha": "\([0-9a-f]\{10\}\).*/\1/p' | head -1)
[ -n "$SHA" ] || { echo "Could not read the latest commit from GitHub"; exit 1; }
echo "== Shipping $SHA"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
curl -fsSL "https://codeload.github.com/$REPO/tar.gz/$SHA" | tar xz -C "$WORK" --strip-components=1

# The disk filled on 8 Dec 2026 and a build stopped half way ("no space left on device"). Each local build is
# ~1.5 GB; drop the images no container uses (the running app keeps its own, so it carries on serving) and the
# build cache before building. Anything dropped can be rebuilt from its commit.
sudo docker image prune -af >/dev/null 2>&1 || true
sudo docker builder prune -af >/dev/null 2>&1 || true
echo "== Disk: $(df -h / | awk 'NR==2{print $4" free of "$2}')"
echo "== Build (a few minutes on this machine)"
sudo docker build -q -t "urbanhealth-local:$SHA" "$WORK" >/dev/null
echo "built urbanhealth-local:$SHA"

echo "== Release"
SRC=/opt/urbanhealth/repo/deploy/gcp
ENVY="$SRC/env.yaml"
sudo install -d -m 0755 "$SRC"
for kv in "APP_VERSION:$SHA" "APP_BUILT:$(date -u +%Y-%m-%dT%H:%M:%SZ)"; do
  n=${kv%%:*}; v=${kv#*:}
  if sudo grep -q "^${n}:" "$ENVY"; then sudo sed -i "s|^${n}:.*|${n}: \"${v}\"|" "$ENVY"
  else echo "${n}: \"${v}\"" | sudo tee -a "$ENVY" >/dev/null; fi
done
# New settings from the repo's env.yaml are added; a name already on the box is never changed (13 Dec 2026).
# Before this, a setting added in the repo (SUPPORT_EMAIL, PQC_AT_REST) silently never reached production.
while IFS= read -r line; do
  n=${line%%:*}
  case "$n" in ''|\#*|APP_VERSION|APP_BUILT) continue;; esac
  printf '%s' "$n" | grep -qE '^[A-Z_][A-Z0-9_]*$' || continue
  sudo grep -q "^${n}:" "$ENVY" || { echo "$line" | sudo tee -a "$ENVY" >/dev/null; echo "env: added $n"; }
done < <(grep -E '^[A-Z_][A-Z0-9_]*:[[:space:]]*".*"[[:space:]]*$' "$WORK/deploy/gcp/env.yaml")
# new secret names the code expects; the values stay in Secret Manager
sudo install -m 0644 "$WORK/deploy/gcp/secrets.txt" "$SRC/secrets.txt" 2>/dev/null || true
sudo install -m 0755 "$WORK/deploy/vm/urbanhealth-env" /usr/local/bin/urbanhealth-env
sudo install -m 0755 "$WORK/deploy/vm/release.sh" /usr/local/bin/urbanhealth-release
# the auto-deploy checker itself, so improvements to it reach the server with the next release (13 Dec 2026)
[ -f "$WORK/deploy/vm/autoship.sh" ] && sudo install -m 0755 "$WORK/deploy/vm/autoship.sh" /usr/local/bin/urbanhealth-autoship || true

if sudo CADDYFILE="$WORK/deploy/vm/Caddyfile" /usr/local/bin/urbanhealth-release "urbanhealth-local:$SHA" "$SHA"; then
  echo "== Live and verified: $SHA"
  exit 0
fi
echo "FAILED to release $SHA (see above)"
exit 1
