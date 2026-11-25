#!/usr/bin/env bash
# iCommand360 private incident vault: encrypted, integrity-verified local backups.
# Install a ROOT-OWNED COPY to /usr/local/libexec/icommand360/ before scheduling.
set -Eeuo pipefail
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/bin

APP=/home/lightworld/webapps/cedar-command360
BACKEND="$APP/backend"
EVIDENCE="$BACKEND/private-evidence"
ROOT=/home/lightworld/backups/icommand360
TOOLS=/usr/local/libexec/icommand360
LOCAL_REPOSITORY="$ROOT/encrypted-restic"
PASSWORD=/etc/icommand360/evidence-restic.password
TAG=icommand360-incident-vault
MODE="${1:-backup}"
stage=""
restored_tmp=""
cleanup(){
  if [[ -n "$restored_tmp" ]]; then rm -rf -- "$restored_tmp"; fi
  if [[ -n "$stage" ]]; then rm -rf -- "$stage"; fi
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

if [[ "$EUID" -ne 0 ]]; then echo "Backup requires protected root service." >&2; exit 1; fi
if [[ "$MODE" != backup && "$MODE" != verify ]]; then
  echo "Usage: evidence-backup.sh [backup|verify]" >&2; exit 2
fi
if [[ ! -f "$TOOLS/verify-evidence-snapshot.py" || ! -f "$BACKEND/.env" ]]; then
  echo "Backup prerequisite missing." >&2; exit 1
fi
# Refuse app-owned symlink redirections before root reads private file bytes.
if [[ ! -d "$EVIDENCE" || "$(realpath -e -- "$EVIDENCE")" != "$EVIDENCE" ]]; then
  echo "Private evidence root is missing or resolves through a symlink." >&2
  exit 1
fi
mkdir -p "$ROOT"
chmod 0700 "$ROOT"
# The daily unit has ProtectSystem=full: only the root operator's bootstrap
# may create/change /etc/icommand360. Scheduled jobs just validate it.
if [[ ! -d /etc/icommand360 || "$(stat -c '%a:%U' /etc/icommand360)" != "700:root" ]]; then
  echo "Root-owned private backup-key directory is not configured safely." >&2
  exit 1
fi
exec 9>"$ROOT/.evidence-backup.lock"
if ! flock -n 9; then echo "Another incident-evidence backup is active." >&2; exit 1; fi
if [[ ! -f "$PASSWORD" ]]; then
  if [[ -f "$LOCAL_REPOSITORY/config" ]]; then
    echo "Encrypted repository exists but its password is missing; refusing to rotate." >&2; exit 1
  fi
  openssl rand -hex 32 > "$PASSWORD"
fi
[[ "$(stat -c '%a:%U' "$PASSWORD")" == "600:root" ]] || {
  echo "Backup password file permissions or owner are unsafe." >&2; exit 1;
}
if [[ ! -f "$LOCAL_REPOSITORY/config" ]]; then
  if [[ "$MODE" == verify ]]; then echo "No initialized backup repository." >&2; exit 1; fi
  install -d -m 0700 -o root -g root "$LOCAL_REPOSITORY"
  restic --repo "$LOCAL_REPOSITORY" --password-file "$PASSWORD" init >/dev/null
fi
if [[ "$(stat -c '%U' "$LOCAL_REPOSITORY")" != root ]]; then
  echo "Encrypted repository has an unexpected owner." >&2; exit 1;
fi

restic_vault(){
  RESTIC_CACHE_DIR="$ROOT/.restic-cache" \
    restic --repo "$1" --password-file "$PASSWORD" "${@:2}"
}
verify_repository(){
  local repo="$1" snapshot id stage_path
  restored_tmp="$(mktemp -d "$ROOT/.restore-check.XXXXXX")"
  restic_vault "$repo" check --quiet
  snapshot="$(restic_vault "$repo" snapshots --json --tag "$TAG")"
  readarray -t parsed < <(printf '%s' "$snapshot" | python3 -c '
import json,sys
data=json.load(sys.stdin)
if not data:sys.exit(1)
entry=max(data,key=lambda x:x["time"])
paths=[p for p in entry["paths"] if "/.evidence-staging." in p]
if len(paths)!=1:sys.exit(1)
print(entry["id"])
print(paths[0])
')
  if [[ "${#parsed[@]}" -ne 2 ]]; then
    echo "No valid evidence snapshot metadata found." >&2
    rm -rf -- "$restored_tmp"
    return 1
  fi
  id="${parsed[0]}"
  stage_path="${parsed[1]}"
  echo "ENCRYPTED_SNAPSHOT_RESTORE_CHECK repository=$([[ "$repo" == "$LOCAL_REPOSITORY" ]] && echo local || echo configured-offsite)"
  if ! restic_vault "$repo" restore "$id" --target "$restored_tmp" --quiet; then
    rm -rf -- "$restored_tmp"
    echo "Encrypted snapshot decryption/restore failed." >&2
    return 1
  fi
  if ! python3 "$TOOLS/verify-evidence-snapshot.py" verify \
      "$restored_tmp$stage_path/manifest.json" \
      "$restored_tmp$stage_path/database.dump" \
      "$restored_tmp$EVIDENCE"; then
    rm -rf -- "$restored_tmp"
    return 1
  fi
  rm -rf -- "$restored_tmp"
}
if [[ "$MODE" == verify ]]; then
  verify_repository "$LOCAL_REPOSITORY"
  echo "ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED"
  exit 0
fi

# Pin a single immutable GitHub-verified Django runtime for the ENTIRE
# snapshot transaction. Never mix model versions if current is switched while
# backup is in progress. The original evidence directory and secret .env stay
# outside GitHub releases; no production keys enter GitHub or the manifest.
ACTIVE_RELEASE="$(readlink -f "$APP/runtime/current")"
if [[ "$ACTIVE_RELEASE" != "$APP/runtime/releases/"* ||
      ! -s "$ACTIVE_RELEASE/manifest.json" ||
      ! -s "$ACTIVE_RELEASE/.github-verified" ||
      ! -s "$ACTIVE_RELEASE/backend/manage.py" ||
      ! -s "$ACTIVE_RELEASE/python-deps/django/__init__.py" ]]; then
  echo "Cannot audit private evidence without a verified GitHub Django runtime." >&2
  exit 1
fi
RUNTIME_BACKEND="$ACTIVE_RELEASE/backend"
RUNTIME_DEPS="$ACTIVE_RELEASE/python-deps"

free_kb="$(df -Pk "$ROOT" | awk 'NR==2{print $4}')"
if ((free_kb < 4*1024*1024)); then
  echo "Less than 4 GiB free: refusing extra backup staging on shared server." >&2
  exit 1
fi
stage="$(mktemp -d "$ROOT/.evidence-staging.XXXXXX")"
echo "EVIDENCE_BACKUP_BEGIN"
# Inventory BEFORE the database transaction snapshot, then AFTER pg_dump.
# Otherwise a record added between dump and inventory could be omitted from
# the restored database despite its attachment being present in the snapshot.
runuser -u lightworld -- env \
  IC_RUNTIME_BACKEND="$RUNTIME_BACKEND" \
  IC_RUNTIME_DEPS="$RUNTIME_DEPS" \
  IC_PRIVATE_VAULT="$EVIDENCE" /bin/bash -c '
  set -Eeuo pipefail
  cd "$IC_RUNTIME_BACKEND"
  set -a
  source /home/lightworld/webapps/cedar-command360/backend/.env
  set +a
  export PYTHONPATH="$IC_RUNTIME_DEPS"
  export IC_EVIDENCE_ROOT="$IC_PRIVATE_VAULT"
  export PYTHONDONTWRITEBYTECODE=1
  /usr/bin/python3.11 manage.py audit_incident_evidence
' > "$stage/audit-before.json"
# All app-controlled scripts and the .env run AS lightworld, never as root.
# Root only owns the installed backup wrapper and crypto repository.
runuser -u lightworld -- /bin/bash -c '
  set -Eeuo pipefail
  cd /home/lightworld/webapps/cedar-command360/backend
  set -a; source .env; set +a
  python3 /usr/local/libexec/icommand360/safe-pgdump.py
' > "$stage/database.dump"
if [[ ! -s "$stage/database.dump" ]]; then echo "Empty database dump." >&2; exit 1; fi
runuser -u lightworld -- env \
  IC_RUNTIME_BACKEND="$RUNTIME_BACKEND" \
  IC_RUNTIME_DEPS="$RUNTIME_DEPS" \
  IC_PRIVATE_VAULT="$EVIDENCE" /bin/bash -c '
  set -Eeuo pipefail
  cd "$IC_RUNTIME_BACKEND"
  set -a
  source /home/lightworld/webapps/cedar-command360/backend/.env
  set +a
  export PYTHONPATH="$IC_RUNTIME_DEPS"
  export IC_EVIDENCE_ROOT="$IC_PRIVATE_VAULT"
  export PYTHONDONTWRITEBYTECODE=1
  /usr/bin/python3.11 manage.py audit_incident_evidence
' > "$stage/audit.json"
if ! cmp -s "$stage/audit-before.json" "$stage/audit.json"; then
  echo "Evidence changed during PostgreSQL dump; backup needs a fresh run." >&2
  exit 1
fi
python3 "$TOOLS/verify-evidence-snapshot.py" prepare \
  "$stage/audit.json" "$stage/database.dump" "$stage/manifest.json"
# Never include the live .env, keys, or application source in the restic snapshot.
restic_vault "$LOCAL_REPOSITORY" backup --quiet --tag "$TAG" "$EVIDENCE" "$stage"
runuser -u lightworld -- env \
  IC_RUNTIME_BACKEND="$RUNTIME_BACKEND" \
  IC_RUNTIME_DEPS="$RUNTIME_DEPS" \
  IC_PRIVATE_VAULT="$EVIDENCE" /bin/bash -c '
  set -Eeuo pipefail
  cd "$IC_RUNTIME_BACKEND"
  set -a
  source /home/lightworld/webapps/cedar-command360/backend/.env
  set +a
  export PYTHONPATH="$IC_RUNTIME_DEPS"
  export IC_EVIDENCE_ROOT="$IC_PRIVATE_VAULT"
  export PYTHONDONTWRITEBYTECODE=1
  /usr/bin/python3.11 manage.py audit_incident_evidence
' > "$stage/audit-after.json"
if ! cmp -s "$stage/audit.json" "$stage/audit-after.json"; then
  echo "Evidence inventory changed during snapshot; backup must be re-run." >&2
  exit 1
fi
verify_repository "$LOCAL_REPOSITORY"
# Root-only proof that the *specific* latest local snapshot was decrypted,
# restored, and checked. The remote copier refuses all snapshots without
# this receipt, preventing accidentally copying an incomplete local backup.
restic_vault "$LOCAL_REPOSITORY" snapshots --json --tag "$TAG" |
  /usr/bin/python3 "$TOOLS/write-verified-snapshot.py"
echo "ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED"
# Without an approved, authenticated off-server destination, no egress occurs.
# The encryption key is local and MUST be separately escrowed before offsite use.
echo "OFFSITE_STATUS=NOT_CONFIGURED local_snapshot_is_not_disaster_recovery"
