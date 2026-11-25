#!/usr/bin/env bash
# Project-only staged Django/scheduled-jobs cutover to an already verified GitHub release.
# No production migration is ever run by this helper. All database checks are read-only.
set -Eeuo pipefail
umask 027
ROOT=/home/lightworld/webapps/cedar-command360
MODE="${1:-}"
TAG="${2:-}"
if [[ "$MODE" != rehearse && "$MODE" != api && "$MODE" != jobs ]]; then
 echo 'Usage: activate-backend-runtime.sh rehearse|api|jobs icommand360-vX.Y.Z' >&2
 exit 2
fi
if [[ ! "$TAG" =~ ^icommand360-v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
 echo "Invalid project release tag" >&2;exit 2
fi
[[ "$(id -u)" = 0 ]] || { echo "Root required for authorized service migration" >&2;exit 2; }
test -f /home/lightworld/SHARED_VPS_DEPLOYMENT_POLICY_20261121.md
exec 8>/run/lock/icommand360-deploy.lock
flock -n 8 || { echo "Project deploy lock busy" >&2;exit 75; }
exec 9>/run/lock/lightworld-deploy/heavy-deploy.lock
flock -n 9 || { echo "Shared deployment lock busy" >&2;exit 75; }
RELEASE="$(readlink -f "$ROOT/runtime/current")"
[[ "$RELEASE" = "$ROOT/runtime/releases/"* ]] || { echo "No active GitHub release" >&2;exit 1; }
[[ -f "$RELEASE/.github-verified" && -f "$RELEASE/manifest.json" ]] || exit 1
[[ "$(cat "$RELEASE/.github-verified")" = "$TAG" ]] || {
 echo "Requested tag is not the currently active release" >&2;exit 1; }
[[ "$(gh release view "$TAG" -R christianagbotah/icommand360 --json isPrerelease --jq '.isPrerelease')" = false ]] || exit 1
SHA="$(python3 - "$RELEASE/manifest.json" <<'PY'
import json,sys
v=json.load(open(sys.argv[1]))
assert v["application"] == "icommand360" and v["backend_python"] == "3.11"
assert v["backend_entry"] == "backend/config/wsgi.py"
assert v["python_dependencies"] == "python-deps"
print(v["source_sha"])
PY
)"
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || exit 1
[[ -s "$RELEASE/python-deps/django/__init__.py" &&
   -s "$RELEASE/python-deps/gunicorn/__init__.py" ]] || {
 echo "Active GitHub release does not contain locked Python runtime" >&2;exit 1; }
[[ "$(cat "$ROOT/backend/runtime-requirements.lock")" = "$(cat "$RELEASE/backend/runtime-requirements.lock")" ]] || {
 echo "Exact on-VPS review lock does not match signed GitHub runtime lock" >&2;exit 1; }
# Both Python and database are retained in their current private environment;
# no pycache or generated source is added to immutable releases.
runuser -u lightworld -- /bin/bash -c '
 set -Eeuo pipefail
 cd /home/lightworld/webapps/cedar-command360/runtime/current/backend
 set -a
 source /home/lightworld/webapps/cedar-command360/backend/.env
 set +a
 export PYTHONPATH=/home/lightworld/webapps/cedar-command360/runtime/current/python-deps
 export PYTHONDONTWRITEBYTECODE=1
 export IC_EVIDENCE_ROOT=/home/lightworld/webapps/cedar-command360/backend/private-evidence
 /usr/bin/python3.11 manage.py check --verbosity 0
 /usr/bin/python3.11 manage.py migrate --check --noinput --verbosity 0
 /usr/bin/python3.11 - <<'PY'
import os
from pathlib import Path
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()
from django.conf import settings
from django.db import connection
expected=Path("/home/lightworld/webapps/cedar-command360/backend/private-evidence").resolve()
if settings.IC_EVIDENCE_ROOT != expected:
    raise SystemExit("Private evidence vault unexpectedly moved")
if settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS:
    raise SystemExit("Real-client uploads unexpectedly enabled")
with connection.cursor() as cursor:
    cursor.execute("SELECT 1")
    if cursor.fetchone() != (1,):
        raise SystemExit("Read-only DB connectivity verification failed")
print("BACKEND_DB_READ_ONLY_AND_VAULT_PATH_VERIFIED")
PY
'
for unit in cedar-command360-api.service cedar-command360-db.service cedar-command360-web.service; do
 systemctl is-active --quiet "$unit" || { echo "Unhealthy prerequisite $unit" >&2;exit 1; }
done
[[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]] || exit 1
[[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]] || exit 1
echo "GITHUB_DJANGO_REHEARSAL_PASSED tag=$TAG source=$SHA"
if [[ "$MODE" = rehearse ]];then exit 0;fi
if [[ "$MODE" = jobs ]];then
 # Only switch jobs after current production API has already activated this runtime.
 [[ "$(systemctl show cedar-command360-api.service -p WorkingDirectory --value)" = "$ROOT/runtime/current/backend" ]] || {
     echo "GitHub backend API working directory not active" >&2;exit 1;
   }
 systemctl show cedar-command360-api.service -p ExecStart --value |
   grep -Fq '/usr/bin/python3.11 -m gunicorn' || {
     echo "API is not running GitHub-built Python runtime" >&2;exit 1;
   }
 units=(icommand360-controlroom-sla.service icommand360-patrol-exceptions.service icommand360-scanner-health.service)
 for unit in "${units[@]}"; do
   [[ "$(systemctl is-active "$unit")" != active ]] || {
     echo "Cannot replace settings while a scheduled job is executing: $unit" >&2;exit 75; }
 done
 # Preflight all overrides before writing any; trap restores all originals
 # if a job cannot start or its on-demand health smoke is unsuccessful.
 for unit in "${units[@]}"; do
   if [[ -e "/etc/systemd/system/$unit.d/20-github-runtime.conf" ]];then
     echo "Prior scheduled-job override exists; refusing partial replace: $unit" >&2
     exit 1
   fi
 done
 rollback_jobs(){
   for rollback_unit in "${units[@]}";do
     rm -f "/etc/systemd/system/$rollback_unit.d/20-github-runtime.conf"
   done
   systemctl daemon-reload
   echo "SCHEDULED_JOBS_RESTORED_TO_LEGACY_RUNTIME" >&2
 }
 trap rollback_jobs ERR
 for unit in "${units[@]}"; do
   folder="/etc/systemd/system/$unit.d"
   mkdir -p "$folder"
   case "$unit" in
    icommand360-controlroom-sla.service) exec_line='/usr/bin/python3.11 manage.py scan_control_room_slas --days 30' ;;
    icommand360-patrol-exceptions.service) exec_line='/usr/bin/python3.11 manage.py scan_patrol_exceptions --days 30' ;;
    icommand360-scanner-health.service) exec_line='/usr/bin/python3.11 manage.py check_incident_evidence_scanner' ;;
   esac
   cat > "$folder/20-github-runtime.conf" <<UNIT
[Service]
WorkingDirectory=$ROOT/runtime/current/backend
Environment=PYTHONPATH=$ROOT/runtime/current/python-deps
Environment=IC_EVIDENCE_ROOT=$ROOT/backend/private-evidence
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=
ExecStart=$exec_line
UNIT
 done
 systemctl daemon-reload
 for unit in "${units[@]}";do
   systemctl start "$unit"
   [[ "$(systemctl show "$unit" -p Result --value)" = success ]] || {
     echo "One-shot job smoke failed: $unit" >&2
     false
   }
   echo "VERIFIED_GITHUB_SCHEDULED_JOB=$unit"
 done
 [[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]]
 for timer in icommand360-controlroom-sla.timer icommand360-patrol-exceptions.timer icommand360-scanner-health.timer icommand360-evidence-backup.timer;do
   systemctl is-active --quiet "$timer"
 done
 trap - ERR
 echo "JOBS_CUTOVER_COMPLETED_BACKUP_SCRIPT_UNCHANGED"
 exit 0
fi

# API live switch: backup the current unit drop-in and rollback automatically
# if the API fails its HTTP or security smoke tests.
unit=cedar-command360-api.service
dir="/etc/systemd/system/$unit.d"
override="$dir/20-github-runtime.conf"
mkdir -p "$dir"
backup="$(mktemp /tmp/icommand-api-unit-old.XXXXXXXX)"
prior=0
if [[ -e "$override" ]];then
 cp -a "$override" "$backup";prior=1
else : > "$backup";fi
rollback_api(){
 if ((prior));then cp -a "$backup" "$override";else rm -f "$override";fi
 systemctl daemon-reload
 systemctl restart "$unit" || true
}
cat > "$override" <<UNIT
[Service]
WorkingDirectory=$ROOT/runtime/current/backend
Environment=PYTHONPATH=$ROOT/runtime/current/python-deps
Environment=IC_EVIDENCE_ROOT=$ROOT/backend/private-evidence
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=
ExecStart=/usr/bin/python3.11 -m gunicorn config.wsgi:application --bind 127.0.0.1:8184 --workers 2 --timeout 60 --access-logfile -
UNIT
systemctl daemon-reload
if ! systemctl restart "$unit";then
 echo "API restart failed; rolling back original unit" >&2
 rollback_api;rm -f "$backup";exit 1
fi
live_ok=0
for trial in $(seq 1 12);do
 code="$(curl -sS --max-time 4 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/ 2>/dev/null || true)"
 if [[ "$code" = 200 ]];then live_ok=1;break;fi
 sleep 2
done
if [[ "$live_ok" != 1 ]] ||
 [[ "$(curl -sS --max-time 7 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" != 200 ]] ||
 [[ "$(curl -sS --max-time 7 -o /dev/null -w '%{http_code}' 'https://icommand360.lightworldtech.com/api/v1/me/')" != 403 ]] ||
 [[ "$(curl -sS --max-time 7 -o /dev/null -w '%{http_code}' 'https://icommand360.lightworldtech.com/api/v1/auth/demo-accounts/')" != 200 ]];then
 echo "API security/function smoke failed; restoring original service" >&2
 rollback_api;rm -f "$backup";exit 1
fi
rm -f "$backup"
echo "GITHUB_DJANGO_API_ACTIVATED tag=$TAG sha=$SHA"
echo "BACKEND_LEGACY_SOURCE_AND_VENV_PRESERVED_FOR_BACKUP_ROLLBACK"
