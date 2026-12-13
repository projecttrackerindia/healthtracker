#!/usr/bin/env bash
# Automatic deploys, pulled by the VM itself (9 Dec 2026).
#
# A timer runs this every 5 minutes. It ships the newest commit on main only when:
#   * it is not what urbanhealth.in already runs, and
#   * GitHub's checks for that commit have all finished green: the four test parts and the phone check.
# A red commit is remembered and never retried; the next green one ships. A ship already running is never doubled.
#
# Why pull and not push: a push from GitHub would need a key or login to this server stored in GitHub. Here the
# server only reads the public repository, so there is no secret anywhere to leak or rotate.
#
#   Pause:   sudo touch /opt/urbanhealth/autoship.off      Resume:  sudo rm /opt/urbanhealth/autoship.off
#   Log:     sudo tail -50 /var/log/urbanhealth-autoship.log
set -uo pipefail
REPO="projecttrackerindia/healthtracker"
STATE=/opt/urbanhealth/autoship
LOG=/var/log/urbanhealth-autoship.log
API=https://api.github.com/repos/$REPO
mkdir -p "$STATE"
say() { echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }

[ -e /opt/urbanhealth/autoship.off ] && exit 0
exec 9>>"$STATE/lock"
flock -n 9 || exit 0                       # a ship (automatic or by hand through this script) is already running

SHA=$(curl -fsS --max-time 20 "$API/commits/main" | sed -n 's/^  "sha": "\([0-9a-f]\{40\}\)".*/\1/p' | head -1)
[ -n "$SHA" ] || { say "could not read main from GitHub"; exit 0; }
SHORT=${SHA:0:10}
LIVE=$(curl -fsS --max-time 10 http://127.0.0.1:8080/api/health 2>/dev/null | sed -n 's/.*"version":"\([0-9a-f]*\)".*/\1/p')
[ "$LIVE" = "$SHORT" ] && exit 0
grep -qx "$SHA" "$STATE/rejected" 2>/dev/null && exit 0

# the checks GitHub ran for this commit (public repository: no login needed)
RUNS=$(curl -fsS --max-time 20 -H "Accept: application/vnd.github+json" "$API/commits/$SHA/check-runs?per_page=100") || { say "$SHORT: could not read checks"; exit 0; }
VERDICT=$(printf '%s' "$RUNS" | python3 -c '
import json, re, sys
runs = [r for r in json.load(sys.stdin).get("check_runs", []) if re.match(r"^(test \(part \d of 4\)|phones)$", r.get("name", ""))]
tests = [r for r in runs if r["name"].startswith("test")]
if len(tests) < 4 or not any(r["name"] == "phones" for r in runs):
    print("wait"); sys.exit()
if any(r["status"] != "completed" for r in runs):
    print("wait"); sys.exit()
bad = [r["name"] for r in runs if r.get("conclusion") not in ("success",)]
print("red " + ", ".join(bad) if bad else "green")
')
case "$VERDICT" in
  wait) exit 0 ;;
  green) ;;
  # Red checks are looked at again on the next run, so a flaky job that is re-run green still ships (13 Dec 2026).
  # Said once per commit, so the log is not filled every few minutes. Only a failed ship is never retried.
  red*) grep -qx "$SHA" "$STATE/red" 2>/dev/null || { say "$SHORT: not shipped yet, checks failed (${VERDICT#red }); waiting for a re-run"; echo "$SHA" >> "$STATE/red"; }; exit 0 ;;
  *) say "$SHORT: could not read the checks ($VERDICT)"; exit 0 ;;
esac

say "$SHORT: checks green, shipping (live was ${LIVE:-unknown})"
if curl -fsSL --max-time 60 "https://raw.githubusercontent.com/$REPO/$SHA/deploy/vm/vm-ship.sh" | AUTOSHIP=1 bash -s -- "$SHA" >> "$LOG" 2>&1; then
  say "$SHORT: live and verified"
else
  say "$SHORT: ship FAILED; the previous version keeps serving. Not retried."
  echo "$SHA" >> "$STATE/rejected"
fi
