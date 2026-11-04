#!/usr/bin/env bash
# U0.11 G5 helpers (design §5, §6, §8; AC3, AC7, AC13). The Owner runs them;
# Claude cannot reach the production Mac or the bucket logins.
#
#   uat/u0_11_g5.sh drill   <dump.age> <counts.json.age> <key-file>   # on staging
#   uat/u0_11_g5.sh timer                                             # on production, as sawat
#   uat/u0_11_g5.sh skipped-night                                     # on production, as sawat
#
# drill: downloads are done by hand from the R2 dashboard; put the seconds that
# took in DOWNLOAD_SECONDS (default: not timed). Delete the key file afterwards.
set -euo pipefail

TARGET_SECONDS=$((4 * 3600))   # Q7: back on a clean host in under 4 hours
LABEL="com.southeastcanopy.cucumber-backup"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/cucumber/production/logs/backup.log"

drill() {
  local dump="$1" counts="$2" key="$3" name base copy_epoch start t_decrypt t_restore total
  [[ -f "$dump" && -f "$counts" && -f "$key" ]] || { echo "Missing a file." >&2; exit 2; }
  name="$(basename "$dump" .dump.age)"
  # cucumber-production-2026-11-05-0200-nightly-2026.11.1 -> 2026-11-05 02:00 Bangkok
  base="$(sed -E 's/^cucumber-[a-z]+-([0-9]{4}-[0-9]{2}-[0-9]{2})-([0-9]{2})([0-9]{2})-.*/\1 \2:\3/' <<<"$name")"
  copy_epoch="$(TZ=Asia/Bangkok date -j -f '%Y-%m-%d %H:%M' "$base" +%s)"
  local work; work="$(mktemp -d)"; chmod 700 "$work"; trap 'rm -rf "$work"' EXIT

  start=$SECONDS
  age -d -i "$key" -o "$work/$name.dump" "$dump"
  age -d -i "$key" -o "$work/$name.counts.json" "$counts"
  t_decrypt=$((SECONDS - start))

  cd "$(dirname "$0")/.."
  start=$SECONDS
  uv run --no-dev python -m scripts.restore staging "$work/$name.dump" --counts "$work/$name.counts.json" \
    | tee "$work/restore.out"
  t_restore=$((SECONDS - start))
  total=$(( ${DOWNLOAD_SECONDS:-0} + t_decrypt + t_restore ))

  cat <<REPORT

--- Paste into the U0.11 verify note (AC13) ---
Copy:     $name
Copy age: $(( ($(date +%s) - copy_epoch) / 3600 )) h at restore time (Q7 allows 24 h of loss)
Download: ${DOWNLOAD_SECONDS:-not timed} s (by hand)
Decrypt:  ${t_decrypt} s
Restore + check: ${t_restore} s (the check runs inside restore; its line is the last one above)
Total:    ${total} s, target ${TARGET_SECONDS} s: $([[ $total -lt $TARGET_SECONDS ]] && echo PASS || echo OVER)
Check:    $(grep '^Restore checked' "$work/restore.out" || echo 'NO "Restore checked" LINE: FAIL')
(Deploy of the copy's version first is not in these times; add it if you timed it.)
REPORT
}

timer() {
  plutil -lint "$PLIST"
  launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 \
    || launchctl bootstrap "gui/$(id -u)" "$PLIST"
  launchctl print "gui/$(id -u)/$LABEL" | grep -E 'state|hour|minute|program'
  echo "Loaded. Expect 02:00 daily (Bangkok). To prove it fires without waiting:"
  echo "  launchctl kickstart -k gui/$(id -u)/$LABEL ; tail -n 5 $LOG"
  echo "Tomorrow morning: ls -l ~/cucumber/production/backups/*nightly* and look for a log line dated 02:0x."
}

skipped_night() {
  cat <<TEXT
AC7 proof: stop the timer for one night and wait for the HetrixTools email.
  1. launchctl bootout gui/$(id -u)/$LABEL
  2. Note the time of the last heartbeat in HetrixTools (last good run).
  3. Wait until 26 h after it. Expect the email (and no Discord message).
  4. launchctl bootstrap gui/$(id -u) $PLIST
     launchctl kickstart gui/$(id -u)/$LABEL   # a good run; heartbeat resumes, alert clears
  Write down: last heartbeat time, email arrival time.
Failure alert (AC6) on staging: start 'uv run --no-dev python -m scripts.backup staging',
turn Wi-Fi off during the upload step, expect one Discord "Backup failed at upload on staging".
TEXT
}

case "${1:-}" in
  drill) shift; [[ $# -eq 3 ]] || { sed -n 3,8p "$0"; exit 2; }; drill "$@" ;;
  timer) timer ;;
  skipped-night) skipped_night ;;
  *) sed -n 3,8p "$0"; exit 2 ;;
esac
