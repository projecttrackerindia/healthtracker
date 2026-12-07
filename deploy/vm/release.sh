#!/usr/bin/env bash
# Put a new build on the VM. Run over SSH by the GitHub workflow, and by vm-ship.sh; safe to run by hand.
#   release.sh <image> <commit-sha>
#   CADDYFILE=/path/to/Caddyfile release.sh ...   also brings Caddy's settings up to date (a graceful reload)
#
# No downtime (7 Dec 2026). Before this, a release stopped the running container and started the new one, and for
# the 10-20 seconds the new one took to boot every visitor got an error. Now:
#   1. the new build starts beside the old one, on 127.0.0.1:8081, and must report the new commit;
#   2. the service restarts on the new build. While port 8080 is down, Caddy sends requests to 8081 instead
#      (see the Caddyfile: the first upstream that answers, with retries while connecting);
#   3. once 8080 reports the new commit, the stand-in on 8081 is stopped.
# If the new build does not come up in step 1, nothing has been touched and the old one keeps serving.
set -euo pipefail
IMAGE="$1"; SHA="${2:-}"
NEXT=urbanhealth-next

sudo install -d -m 0755 /opt/urbanhealth/repo

# Keep system and container logs for 400 days (CERT-In asks for 180), capped at 4 GB. Idempotent.
if [ ! -f /etc/systemd/journald.conf.d/urbanhealth.conf ]; then
  sudo install -d /etc/systemd/journald.conf.d
  printf '[Journal]\nStorage=persistent\nMaxRetentionSec=400day\nSystemMaxUse=4G\n' | sudo tee /etc/systemd/journald.conf.d/urbanhealth.conf >/dev/null
  sudo systemctl restart systemd-journald
fi
# Container output goes to the journal, so it is kept by the rule above.
if ! grep -q -- '--log-driver=journald' /etc/systemd/system/urbanhealth.service; then
  sudo sed -i 's|docker run --rm --name urbanhealth \\|docker run --rm --name urbanhealth --log-driver=journald \\|' /etc/systemd/system/urbanhealth.service
  sudo systemctl daemon-reload
fi
# Virus scanning of uploads (ClamAV). It needs ~1.5 GB of memory, more than an e2-small has spare, so it starts
# only when the machine is big enough: set CLAMAV=1 in /etc/urbanhealth/release.env after moving to e2-medium.
if grep -q '^CLAMAV=1' /etc/urbanhealth/release.env 2>/dev/null; then
  sudo docker network inspect uh >/dev/null 2>&1 || sudo docker network create uh >/dev/null
  if ! sudo docker ps --format '{{.Names}}' | grep -qx clamav; then
    sudo docker rm -f clamav >/dev/null 2>&1 || true
    sudo docker run -d --name clamav --restart unless-stopped --network uh --log-driver=journald clamav/clamav:stable >/dev/null
  fi
  grep -q -- '--network uh' /etc/systemd/system/urbanhealth.service || { sudo sed -i 's|docker run --rm --name urbanhealth |docker run --rm --name urbanhealth --network uh |' /etc/systemd/system/urbanhealth.service; sudo systemctl daemon-reload; }
fi

# Caddy's settings travel with the release too. Checked first, with the same settings Caddy runs with (values in
# caddy.env may hold spaces, such as two domains, so the file is read line by line, as systemd reads it).
caddy_ok() {
  ( while IFS='=' read -r k v; do
      case "$k" in ''|\#*) continue;; esac
      v=${v#\"}; v=${v%\"}; export "$k=$v"
    done < /etc/caddy/caddy.env
    caddy validate --config "$1" --adapter caddyfile ) >/dev/null 2>&1
}
# A reload is graceful: no connection is dropped.
if [ -n "${CADDYFILE:-}" ] && [ -f "$CADDYFILE" ] && ! sudo cmp -s "$CADDYFILE" /etc/caddy/Caddyfile; then
  if caddy_ok "$CADDYFILE"; then
    sudo install -m 0644 "$CADDYFILE" /etc/caddy/Caddyfile
    sudo systemctl reload caddy && echo "caddy: settings updated"
  else
    echo "caddy: the new Caddyfile did not validate; keeping the current one (this release will have a short gap)"
  fi
fi

# A build made on this machine (vm-ship.sh) is already here; anything else comes from Artifact Registry.
if ! sudo docker image inspect "$IMAGE" >/dev/null 2>&1; then
  sudo -E gcloud auth configure-docker "$(echo "$IMAGE" | cut -d/ -f1)" --quiet >/dev/null
  # Each release is ~1.5 GB of image; the disk filled once and a pull failed half way ("no space left on device").
  # Before pulling, drop images no container uses (the running app and ClamAV keep theirs; every build stays in
  # Artifact Registry, so a rollback just pulls it again).
  sudo docker image prune -af >/dev/null 2>&1 || true
  sudo docker builder prune -af >/dev/null 2>&1 || true
  echo "disk: $(df -h / | awk 'NR==2{print $4" free of "$2}')"
  sudo docker pull "$IMAGE"
fi

# Verify the commit, not that something answers: the previous container keeps serving a perfectly good 200
# while a failed release does nothing at all.
live() { curl -fsS --max-time 5 "http://127.0.0.1:$1/api/health" 2>/dev/null | sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p'; }
wait_for() {   # port, tries (5 s apart)
  local v=""
  for i in $(seq 1 "$2"); do
    v=$(live "$1" || true)
    if [ -z "$SHA" ] && [ -n "$v" ]; then return 0; fi
    [ -n "$SHA" ] && [ "$v" = "$SHA" ] && return 0
    [ -n "$v" ] && echo "  :$1 serving $v, waiting for $SHA ($i/$2)" || echo "  :$1 no answer yet ($i/$2)"
    sleep 5
  done
  return 1
}

PREV=$(sed -n 's/^IMAGE=//p' /etc/urbanhealth/release.env)
HANDOVER=0
if grep -q '127.0.0.1:8081' /etc/caddy/Caddyfile 2>/dev/null; then
  # 1. the stand-in: same settings, mounts and network as the service; one worker is plenty for a minute or two
  sudo /usr/local/bin/urbanhealth-env || true
  NET=$(grep -q -- '--network uh' /etc/systemd/system/urbanhealth.service && echo "--network uh" || true)
  sudo docker rm -f "$NEXT" >/dev/null 2>&1 || true
  sudo docker run -d --rm --name "$NEXT" --log-driver=journald $NET \
    --env-file /etc/urbanhealth/app.env -e WEB_CONCURRENCY=1 \
    -v /var/run/cloudsql:/cloudsql -v /opt/urbanhealth/data:/app/data \
    -p 127.0.0.1:8081:8080 "$IMAGE" >/dev/null
  if wait_for 8081 30; then
    HANDOVER=1
    echo "stand-in up on :8081 ($SHA)"
  else
    echo "FAILED: the new build did not start, so nothing was switched and $PREV keeps serving."
    sudo docker logs --tail 40 "$NEXT" 2>&1 || true
    sudo docker rm -f "$NEXT" >/dev/null 2>&1 || true
    exit 1
  fi
fi

# 2. the service moves to the new build (Caddy uses the stand-in meanwhile)
sudo sed -i "s|^IMAGE=.*|IMAGE=$IMAGE|" /etc/urbanhealth/release.env
sudo systemctl restart urbanhealth
if wait_for 8080 30; then
  echo "verified: $(live 8080)"
  # 3. the stand-in goes, letting its last requests finish
  [ "$HANDOVER" = 1 ] && { sudo docker stop -t 20 "$NEXT" >/dev/null 2>&1 || true; }
  sudo docker image prune -f >/dev/null 2>&1 || true
  exit 0
fi

echo "FAILED: the service does not report $SHA. Putting back $PREV."
sudo journalctl -u urbanhealth -n 30 --no-pager || true
sudo sed -i "s|^IMAGE=.*|IMAGE=$PREV|" /etc/urbanhealth/release.env
sudo systemctl restart urbanhealth
SHA="" wait_for 8080 30 || true
[ "$HANDOVER" = 1 ] && { sudo docker stop -t 20 "$NEXT" >/dev/null 2>&1 || true; }
exit 1
