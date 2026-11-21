#!/usr/bin/env bash
# U1.10a G5: the V.2 import rehearsal, on staging, on a restore of production
# (design §4.3, §5, §8; AC12 to AC16, AC18). Not for production: it ends by
# putting the database back as it was.
#
#   ssh cucumber-staging-remote \
#     'PATH=$HOME/.local/bin:$PATH bash -s -- EXPORT_DIR REPORT_DIR ADMIN' < uat/u1_10a_g5.sh
#
#   EXPORT_DIR  folder with Inventory.csv, product_plants.csv, genus.csv,
#               consolidated_hoya_list.csv and mapping.toml (mounted read-only)
#   REPORT_DIR  a writable folder outside the repo, for the three reports
#   ADMIN       the username of an active Admin account on staging
#
# Steps: 1 check files, 2 dry run (stops here if it fails), 3 stop the app and
# copy the database, 4 real run, 5 repeat run (must write nothing), 6 restore
# the copy (rollback). Reports hold business data: read them, do not paste them.
set -euo pipefail

[[ $# -eq 3 ]] || { sed -n 3,12p "$0"; exit 2; }
EXPORT="$(cd "$1" && pwd)"
mkdir -p "$2" && REPORTS="$(cd "$2" && pwd)"
ADMIN="$3"

HOME_DIR="$HOME/cucumber/staging"
STAMP="$(TZ=Asia/Bangkok date +%Y-%m-%d-%H%M)"
COPY_NAME="$STAMP-preimport-$(cat "$HOME_DIR/current").dump"
FILES=(Inventory.csv product_plants.csv genus.csv consolidated_hoya_list.csv mapping.toml)
TIMES=()
APP_STOPPED=no

# The server's own compose line (release.md, "Admin account"). </dev/null: the script
# arrives on stdin (ssh ... bash -s), and compose would read the rest of it.
dc() {
  ( cd "$HOME_DIR/src" && IMAGE_NAME=cucumber-staging CUCUMBER_VERSION="$(cat ../current)" \
      docker compose -p cucumber-staging --env-file ../secrets.env -f deploy/compose.server.yaml "$@" </dev/null )
}

# plants/batches/events/skus row counts, one line
counts() {
  dc exec -T db psql -U postgres -d cucumber -tAc \
    "select (select count(*) from plants)||'/'||(select count(*) from batches)||'/'||(select count(*) from events)||'/'||(select count(*) from skus)"
}

# import_v2 NAME [extra args]: the export read-only, the reports a separate writable mount.
# --user: the report is made by the container, so it must belong to the person who reads it.
# -e LOGNAME: that uid has no name inside the image, and the importer records who ran it.
import_v2() {
  local name=$1; shift
  dc --profile migrate run --rm -T --user "$(id -u):$(id -g)" -e LOGNAME="$(id -un)" \
    -v "$EXPORT:/export:ro" -v "$REPORTS:/report" migrate \
    python manage.py import_v2 --export /export --as "$ADMIN" \
    --report "/report/v2-import-report-$STAMP-$name.md" "$@"
}

timed() {  # timed LABEL command...: run it, keep its seconds
  local label=$1 start=$SECONDS status=0; shift
  "$@" || status=$?
  TIMES+=("$label: $((SECONDS - start)) s (exit $status)")
  return "$status"
}

finish() {
  echo; echo "--- Times ---"; printf '%s\n' "${TIMES[@]:-none}"
  [[ $APP_STOPPED == yes ]] && echo "WARNING: the app on staging is STOPPED. Restore starts it; or: docker compose ... start app"
  return 0
}
trap finish EXIT

echo "1. Export folder"
for f in "${FILES[@]}"; do [[ -f "$EXPORT/$f" ]] || { echo "Missing $EXPORT/$f" >&2; exit 2; }; done
echo "   all ${#FILES[@]} files present"

echo "2. Dry run"
timed "dry run" import_v2 dry || { echo "Dry run failed: stopping. Read the report in $REPORTS" >&2; exit 1; }

echo "3. Stop the app, copy the database"
dc stop app; APP_STOPPED=yes
BEFORE="$(counts)"
copy_db() { dc exec -T db pg_dump -U postgres -Fc cucumber > "$HOME_DIR/backups/$COPY_NAME"; }
timed "copy before" copy_db
[[ -s "$HOME_DIR/backups/$COPY_NAME" ]] || { echo "The copy is empty" >&2; exit 1; }
echo "   copy $COPY_NAME; plants/batches/events/skus = $BEFORE"

echo "4. Real run"
timed "real run" import_v2 real --commit --backup "$COPY_NAME"
AFTER="$(counts)"; echo "   counts now $AFTER"
[[ $AFTER != "$BEFORE" ]] || { echo "Real run wrote nothing: not expected on a fresh restore" >&2; exit 1; }

echo "5. Repeat run (must write nothing)"
timed "repeat run" import_v2 repeat --commit --backup "$COPY_NAME"
AGAIN="$(counts)"
[[ $AGAIN == "$AFTER" ]] && echo "   PASS: counts unchanged ($AGAIN)" || { echo "   FAIL: $AFTER became $AGAIN" >&2; exit 1; }

echo "6. Rollback: restore the copy"
cd "$HOME/cucumber/tools"
timed "restore" uv run --no-dev python -m scripts.restore staging "$COPY_NAME" --counts-from-source --expect-loss </dev/null
APP_STOPPED=no   # restore starts the app
BACK="$(counts)"
[[ $BACK == "$BEFORE" ]] && echo "   PASS: back to $BACK" || { echo "   FAIL: expected $BEFORE, got $BACK" >&2; exit 1; }
echo "Reports: $REPORTS/v2-import-report-$STAMP-{dry,real,repeat}.md"
