#!/bin/sh
# Nightly backup of the database (accounts, watch progress, the catalog,
# requests, Live TV channels). Runs inside the "backup" container defined in
# docker-compose.yml, which uses the same PostgreSQL image as the database, so
# pg_dump always matches the server.
#
#   backup.sh once      make one backup now, then exit
#   backup.sh nightly   make one every night at BACKUP_TIME (default 03:30)
#
# Each backup is one file, backups/mediaserver-YYYYMMDD-HHMMSS.dump (pg_dump's
# compressed "custom" format, restored with pg_restore; see docs/backups.md).
# A backup is written to a unique temporary name (mktemp), checked with
# pg_restore --list, and only then renamed into place, so a failed dump never replaces a good file.
# The newest BACKUP_KEEP files (default 14) are kept; older ones are deleted.
# If BACKUP_COPY_DIR is set (a second drive), the new file is copied there too
# and the same number kept, but only when that folder holds the marker file
# ".media-server-backups": an unplugged drive leaves an empty mount point
# behind, and copying into it would look like success while protecting nothing.
#
# Everything stays on this computer. Nothing is sent anywhere.
# Plain POSIX sh (the container's shell is BusyBox, not bash).
set -eu
# Backups hold password hashes and watch history: only the owner may read them.
umask 077

BACKUP_DIR=${BACKUP_DIR:-/backups}
BACKUP_KEEP=${BACKUP_KEEP:-14}
BACKUP_KEEP_GIVEN=$BACKUP_KEEP
BACKUP_TIME=${BACKUP_TIME:-03:30}
BACKUP_COPY_DIR=${BACKUP_COPY_DIR:-}
MARKER=.media-server-backups
PGHOST=${PGHOST:-db}
PGUSER=${POSTGRES_USER:-mediauser}
PGDATABASE=${POSTGRES_DB:-mediaserver}
export PGHOST PGUSER PGDATABASE
# PGPASSWORD comes from the environment (docker-compose.yml).

log() { printf '%s backup: %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }

case "$BACKUP_KEEP" in
  *[!0-9]*|*[1-9]*) ;;  # checked next: not a number, or a number with a non-zero digit
  *) BACKUP_KEEP=0 ;;  # "", "0", "00", ...: all zeros
esac
case "$BACKUP_KEEP" in
  *[!0-9]*|0) log "BACKUP_KEEP must be a whole number of 1 or more, not '${BACKUP_KEEP_GIVEN:-$BACKUP_KEEP}'"; exit 2 ;;
esac

# Delete all but the newest $BACKUP_KEEP backups in a folder. Names sort by
# date because of the timestamp, so "newest" is simply "last in order".
prune() {
  dir=$1
  count=$(ls "$dir"/mediaserver-*.dump 2>/dev/null | wc -l)
  extra=$((count - BACKUP_KEEP))
  [ "$extra" -gt 0 ] || return 0
  ls "$dir"/mediaserver-*.dump | head -n "$extra" | while IFS= read -r old; do
    rm -f -- "$old"
    log "removed old backup $(basename "$old") from $dir"
  done
}

# Give a finished temporary file its final name without ever overwriting an
# existing backup: "ln" creates the new name only if it doesn't exist yet (one
# atomic step, so two runs finishing in the same second can't both win), and
# the loser tries "-2", "-3", ... On drives without hard links (exFAT, some
# network shares) ln fails although the name is free; then a plain rename is
# used. Prints the name used.
publish() {
  tmp=$1
  dir=$2
  wanted=$3
  candidate=$wanted
  n=1
  while :; do
    if ln -- "$tmp" "$dir/$candidate" 2>/dev/null; then
      rm -f -- "$tmp"
      echo "$candidate"
      return 0
    fi
    if [ ! -e "$dir/$candidate" ]; then
      mv -- "$tmp" "$dir/$candidate" || return 1
      echo "$candidate"
      return 0
    fi
    n=$((n + 1))
    candidate="${wanted%.dump}-$n.dump"
  done
}

backup_once() {
  if ! mkdir -p "$BACKUP_DIR"; then
    log "FAILED: can't create $BACKUP_DIR"
    return 1
  fi
  # The temporary file is created by mktemp (a unique name, made atomically),
  # so two runs at once (the nightly one and a "once", each in its own
  # container) can't write into each other's file.
  if ! tmp=$(mktemp "$BACKUP_DIR/.mediaserver.XXXXXX.part"); then
    log "FAILED: can't write to $BACKUP_DIR"
    return 1
  fi
  log "dumping database '$PGDATABASE' from $PGHOST..."
  if ! pg_dump --format=custom --compress=6 --file="$tmp"; then
    rm -f -- "$tmp"
    log "FAILED: pg_dump did not finish; the previous backups are untouched"
    return 1
  fi
  # A dump that pg_restore can't read is useless; find out now, not on a bad day.
  if ! pg_restore --list "$tmp" >/dev/null; then
    rm -f -- "$tmp"
    log "FAILED: the new dump can't be read back; it was discarded"
    return 1
  fi
  # The final name is the time it was made. Checked explicitly: in the
  # nightly loop a failure here must not be mistaken for "saved".
  if ! name=$(publish "$tmp" "$BACKUP_DIR" "mediaserver-$(date '+%Y%m%d-%H%M%S').dump"); then
    rm -f -- "$tmp"
    log "FAILED: couldn't move the finished dump into place (is the backup folder full or read-only?)"
    return 1
  fi
  log "saved $BACKUP_DIR/$name ($(du -k "$BACKUP_DIR/$name" | cut -f1) KB)"
  prune "$BACKUP_DIR"

  if [ -n "$BACKUP_COPY_DIR" ]; then
    if [ -f "$BACKUP_COPY_DIR/$MARKER" ]; then
      copy_tmp=$(mktemp "$BACKUP_COPY_DIR/.mediaserver.XXXXXX.part" 2>/dev/null) || copy_tmp=""
      if [ -n "$copy_tmp" ] && cp -- "$BACKUP_DIR/$name" "$copy_tmp" && publish "$copy_tmp" "$BACKUP_COPY_DIR" "$name" >/dev/null; then
        log "second copy saved in $BACKUP_COPY_DIR"
        prune "$BACKUP_COPY_DIR"
      else
        [ -z "$copy_tmp" ] || rm -f -- "$copy_tmp"
        log "WARNING: couldn't write the second copy to $BACKUP_COPY_DIR (is the drive full or read-only?)"
      fi
    else
      log "WARNING: no second copy: $BACKUP_COPY_DIR has no '$MARKER' file (drive unplugged, or not set up yet; see docs/backups.md)"
    fi
  fi
}

# Seconds from now until the next BACKUP_TIME (HH:MM), today or tomorrow.
seconds_until_backup_time() {
  # "08" would be read as an octal number by the shell, so leading zeros go.
  hour=$(echo "${BACKUP_TIME%%:*}" | sed 's/^0//')
  minute=$(echo "${BACKUP_TIME#*:}" | sed 's/^0//')
  target=$((hour * 3600 + minute * 60))
  now=$(( $(date +%H | sed 's/^0//') * 3600 + $(date +%M | sed 's/^0//') * 60 + $(date +%S | sed 's/^0//') ))
  wait=$((target - now))
  [ "$wait" -gt 0 ] || wait=$((wait + 86400))
  echo "$wait"
}

case "${1:-}" in
  once)
    backup_once
    ;;
  nightly)
    case "$BACKUP_TIME" in
      [0-9][0-9]:[0-9][0-9]) ;;
      *) log "BACKUP_TIME must look like 03:30, not '$BACKUP_TIME'"; exit 2 ;;
    esac
    log "nightly backups at $BACKUP_TIME ($(date +%Z)), keeping the last $BACKUP_KEEP in $BACKUP_DIR${BACKUP_COPY_DIR:+ and $BACKUP_COPY_DIR}"
    while :; do
      wait=$(seconds_until_backup_time)
      log "next backup in $((wait / 3600)) h $(((wait % 3600) / 60)) min"
      sleep "$wait"
      backup_once || true  # a failed night is logged; the next night tries again
      sleep 60  # make sure the clock has moved past BACKUP_TIME
    done
    ;;
  *)
    echo "usage: backup.sh once | nightly" >&2
    exit 2
    ;;
esac
