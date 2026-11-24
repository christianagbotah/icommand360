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

if [[ "$EUID" -ne 0 ]]; then echo "Backup requires protected root service." >&2; exit 1; fi
if [[ "$MODE" != backup && "$MODE" != verify ]]; then
  echo "Usage: evidence-backup.sh [backup|verify]" >&2; exit 2
fi
if [[ ! -f "$TOOLS/verify-evidence-snapshot.py" || ! -f "$BACKEND/.env" ]]; then
  echo "Backup prerequisite missing." >&2; exit 1
fi
mkdir -p "$ROOT" /etc/icommand360
chmod 0700 "$ROOT" /etc/icommand360
exec 9>"$ROOT/.evidence-backup.lock"
if ! flock -n 9; then echo "Another incident-evidence backup is active." >&2; exit 1; fi
if [[ ! -f "$PASSWORD" ]]; then
  if [[ -f "$LOCAL_REPOSITORY/config" ]]; then
    echo "Encrypted repository exists but its password is missing; refusing to rotate." >&2; exit 1
  fi
  openssl rand -hex 32 > "$PASSWORD"
fi
[[ "$(stat -c '%a' "$PASSWORD")" == 600 ]] || {
  echo "Backup password file permissions are unsafe." >&2; exit 1;
}
chown root:root "$PASSWORD"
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
  local repo="$1" stage_restore snapshot id stage_path
  stage_restore="$(mktemp -d "$ROOT/.restore-check.XXXXXX")"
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
    rm -rf -- "$stage_restore"
    return 1
  fi
  id="${parsed[0]}"
  stage_path="${parsed[1]}"
  echo "ENCRYPTED_SNAPSHOT_RESTORE_CHECK repository=$([[ "$repo" == "$LOCAL_REPOSITORY" ]] && echo local || echo configured-offsite)"
  if ! restic_vault "$repo" restore "$id" --target "$stage_restore" --quiet; then
    rm -rf -- "$stage_restore"
    echo "Encrypted snapshot decryption/restore failed." >&2
    return 1
  fi
  if ! python3 "$TOOLS/verify-evidence-snapshot.py" verify \
      "$stage_restore$stage_path/manifest.json" \
      "$stage_restore$stage_path/database.dump" \
      "$stage_restore$EVIDENCE"; then
    rm -rf -- "$stage_restore"
    return 1
  fi
  rm -rf -- "$stage_restore"
}
if [[ "$MODE" == verify ]]; then
  verify_repository "$LOCAL_REPOSITORY"
  echo "ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED"
  exit 0
fi

free_kb="$(df -Pk "$ROOT" | awk 'NR==2{print $4}')"
if ((free_kb < 4*1024*1024)); then
  echo "Less than 4 GiB free: refusing extra backup staging on shared server." >&2
  exit 1
fi
stage="$(mktemp -d "$ROOT/.evidence-staging.XXXXXX")"
cleanup(){ rm -rf -- "$stage"; }
trap cleanup EXIT
echo "EVIDENCE_BACKUP_BEGIN"
# All app-controlled scripts and the .env run AS lightworld, never as root.
# Root only owns the external signed backup wrapper and crypto repository.
runuser -u lightworld -- /bin/bash -c '
  set -Eeuo pipefail
  cd /home/lightworld/webapps/cedar-command360/backend
  set -a; source .env; set +a
  python3 /usr/local/libexec/icommand360/safe-pgdump.py
' > "$stage/database.dump"
if [[ ! -s "$stage/database.dump" ]]; then echo "Empty database dump." >&2; exit 1; fi
runuser -u lightworld -- /bin/bash -c '
  set -Eeuo pipefail
  cd /home/lightworld/webapps/cedar-command360/backend
  set -a; source .env; set +a
  .venv/bin/python manage.py audit_incident_evidence
' > "$stage/audit.json"
python3 "$TOOLS/verify-evidence-snapshot.py" prepare \
  "$stage/audit.json" "$stage/database.dump" "$stage/manifest.json"
# Never include the live .env, keys, or application source in the restic snapshot.
restic_vault "$LOCAL_REPOSITORY" backup --quiet --tag "$TAG" "$EVIDENCE" "$stage"
runuser -u lightworld -- /bin/bash -c '
  set -Eeuo pipefail
  cd /home/lightworld/webapps/cedar-command360/backend
  set -a; source .env; set +a
  .venv/bin/python manage.py audit_incident_evidence
' > "$stage/audit-after.json"
if ! cmp -s "$stage/audit.json" "$stage/audit-after.json"; then
  echo "Evidence inventory changed during snapshot; backup must be re-run." >&2
  exit 1
fi
verify_repository "$LOCAL_REPOSITORY"
echo "ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED"
# Without an approved, authenticated off-server destination, no egress occurs.
# The encryption key is local and MUST be separately escrowed before offsite use.
echo "OFFSITE_STATUS=NOT_CONFIGURED local_snapshot_is_not_disaster_recovery"
