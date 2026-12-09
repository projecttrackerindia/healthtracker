#!/usr/bin/env bash
# Turn on automatic deploys on the VM. Run once, on the VM (SSH button in the Google Cloud console):
#
#   curl -fsSL https://raw.githubusercontent.com/projecttrackerindia/healthtracker/main/deploy/vm/autoship-install.sh | bash
#
# Installs deploy/vm/autoship.sh as /usr/local/bin/urbanhealth-autoship and a systemd timer that runs it every
# 5 minutes. Running this again updates the script and keeps the timer.
set -euo pipefail
REPO="projecttrackerindia/healthtracker"
TMP=$(mktemp)
curl -fsSL "https://raw.githubusercontent.com/$REPO/main/deploy/vm/autoship.sh" -o "$TMP"
bash -n "$TMP"
sudo install -m 0755 "$TMP" /usr/local/bin/urbanhealth-autoship
rm -f "$TMP"
sudo install -d -m 0755 /opt/urbanhealth/autoship
sudo touch /opt/urbanhealth/autoship/lock && sudo chmod 0666 /opt/urbanhealth/autoship/lock   # a ship by hand takes the same lock

sudo tee /etc/systemd/system/urbanhealth-autoship.service >/dev/null <<'UNIT'
[Unit]
Description=Urban Health: ship the newest green commit on main
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/urbanhealth-autoship
TimeoutStartSec=40min
UNIT

sudo tee /etc/systemd/system/urbanhealth-autoship.timer >/dev/null <<'UNIT'
[Unit]
Description=Urban Health: check for a new green commit every 5 minutes

[Timer]
OnBootSec=3min
OnUnitInactiveSec=5min
Persistent=true

[Install]
WantedBy=timers.target
UNIT

sudo tee /etc/logrotate.d/urbanhealth-autoship >/dev/null <<'ROT'
/var/log/urbanhealth-autoship.log {
  weekly
  rotate 8
  compress
  missingok
  notifempty
}
ROT

sudo systemctl daemon-reload
sudo systemctl enable --now urbanhealth-autoship.timer
echo "== Automatic deploys are on. Next check: $(systemctl show urbanhealth-autoship.timer -p NextElapseUSecRealtime --value 2>/dev/null || echo 'in 5 minutes')"
echo "   Pause: sudo touch /opt/urbanhealth/autoship.off   Log: sudo tail -50 /var/log/urbanhealth-autoship.log"
