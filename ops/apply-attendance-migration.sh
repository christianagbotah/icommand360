#!/usr/bin/env bash
# iCommand360: explicitly gated additive PostgreSQL attendance table migration.
# No application service is switched by this helper.
set -Eeuo pipefail
umask 027
ROOT=/home/lightworld/webapps/cedar-command360
CMD="${1:-}"
TAG="${2:-}"
[[ "$CMD" = --check || "$CMD" = --apply ]] || {
 echo 'Usage: apply-attendance-migration.sh --check|--apply icommand360-v0.3.N' >&2;exit 2; }
[[ "$TAG" =~ ^icommand360-v0\.3\.[0-9]+$ ]] || {
 echo 'Only reviewed attendance release 0.3.x is eligible' >&2;exit 2; }
[[ "$(id -u)" = 0 ]] || { echo 'Root required' >&2;exit 2; }
test -f /home/lightworld/SHARED_VPS_DEPLOYMENT_POLICY_20261121.md
exec 8>/run/lock/icommand360-deploy.lock
flock -n 8 || { echo 'Project deployment in progress' >&2;exit 75; }
exec 9>/run/lock/lightworld-deploy/heavy-deploy.lock
flock -n 9 || { echo 'Shared deployment in progress' >&2;exit 75; }
for unit in cedar-command360-db.service cedar-command360-web.service cedar-command360-api.service icommand360-evidence-backup.timer;do
 systemctl is-active --quiet "$unit"
done
[[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]]
[[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]]
[[ "$(gh release view "$TAG" -R christianagbotah/icommand360 --json isPrerelease --jq .isPrerelease)" = false ]]
ref_json="$(gh api "repos/christianagbotah/icommand360/git/ref/tags/$TAG")"
ref_type="$(printf '%s' "$ref_json" | python3 -c 'import sys,json;print(json.load(sys.stdin)["object"]["type"])')"
sha="$(printf '%s' "$ref_json" | python3 -c 'import sys,json;print(json.load(sys.stdin)["object"]["sha"])')"
if [[ "$ref_type" = tag ]];then
 sha="$(gh api "repos/christianagbotah/icommand360/git/tags/$sha" --jq '.object.sha')"
fi
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || exit 1
RELEASE="$ROOT/runtime/releases/$sha"
[[ -s "$RELEASE/.migration-stage-only" ]] || {
 echo 'Prepare the verified GitHub release with deploy-github-runtime.sh prepare TAG first.' >&2;exit 1; }
[[ "$(cat "$RELEASE/.migration-stage-only")" = "$TAG" ]] || exit 1
[[ "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["source_sha"])' "$RELEASE/manifest.json")" = "$sha" ]] || exit 1
[[ -s "$RELEASE/python-deps/django/__init__.py" && -s "$RELEASE/backend/operations/migrations/0031_attendancecorrection.py" ]] || exit 1
[[ "$(systemctl show cedar-command360-api.service -p WorkingDirectory --value)" = "$ROOT/runtime/current/backend" ]] || exit 1

run_backend(){
 runuser -u lightworld -- env IC_MIGRATION_RELEASE="$RELEASE" \
  IC_MIGRATION_MODE="$1" /bin/bash -c '
  set -Eeuo pipefail
  cd "$IC_MIGRATION_RELEASE/backend"
  set -a
  source /home/lightworld/webapps/cedar-command360/backend/.env
  set +a
  export PYTHONPATH="$IC_MIGRATION_RELEASE/python-deps"
  export IC_EVIDENCE_ROOT=/home/lightworld/webapps/cedar-command360/backend/private-evidence
  export PYTHONDONTWRITEBYTECODE=1
  /usr/bin/python3.11 - <<'"'"'PYVERIFY'"'"'
import importlib, os
os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
import django
django.setup()
from django.db import connection, migrations
from django.db.migrations.recorder import MigrationRecorder
from django.db.migrations.executor import MigrationExecutor
from django.conf import settings
from pathlib import Path
mig=importlib.import_module("operations.migrations.0031_attendancecorrection")
operations=mig.Migration.operations
assert len(operations)==2 and type(operations[0]) is migrations.CreateModel
assert type(operations[1]) is migrations.AddConstraint
assert operations[0].name=="AttendanceCorrection" and operations[1].model_name=="attendancecorrection"
assert settings.IC_EVIDENCE_ROOT == Path("/home/lightworld/webapps/cedar-command360/backend/private-evidence").resolve()
assert not settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS
executor=MigrationExecutor(connection)
loader=executor.loader
applied=MigrationRecorder(connection).applied_migrations()
assert ("operations","0030_incidentevidence_retention_last_review_note_and_more") in applied, "Baseline migration 0030 not applied"
node=("operations","0031_attendancecorrection")
assert node in loader.graph.nodes
plan=executor.migration_plan([node])
unexpected=[(m.app_label,m.name) for m,backwards in plan if (m.app_label,m.name)!=node or backwards]
assert not unexpected, "Migration graph contains unrelated/unexpected operations"
already=node in applied
print("ADDITIVE_ATTENDANCE_MIGRATION_PLAN_CHECK_OK previous_0030=applied target_0031="+("applied" if already else "pending"))
PYVERIFY
  '
}
run_backend check
if [[ "$CMD" = --check ]];then
 echo "READ_ONLY_PLAN_OK tag=$TAG sha=$sha"
 exit 0
fi
[[ "$(systemctl show icommand360-evidence-backup.service -p ActiveState --value)" = inactive ]] || {
 echo 'Backup already running, refusing concurrent schema migration' >&2;exit 75; }
echo "ATTENDANCE_MIGRATION_PREBACKUP_START utc=$(date -u +%FT%TZ)"
systemctl start icommand360-evidence-backup.service
[[ "$(systemctl show icommand360-evidence-backup.service -p Result --value)" = success ]]
[[ "$(systemctl show icommand360-evidence-backup.service -p ExecMainStatus --value)" = 0 ]]
echo "ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED_BEFORE_MIGRATION"
# Additive-only migration from exactly the restored and checksum-validated
# GitHub artifact. Nothing is applied to finance/payroll or evidence.
runuser -u lightworld -- env IC_MIGRATION_RELEASE="$RELEASE" /bin/bash -c '
 set -Eeuo pipefail
 cd "$IC_MIGRATION_RELEASE/backend"
 set -a;source /home/lightworld/webapps/cedar-command360/backend/.env;set +a
 export PYTHONPATH="$IC_MIGRATION_RELEASE/python-deps"
 export IC_EVIDENCE_ROOT=/home/lightworld/webapps/cedar-command360/backend/private-evidence
 export PYTHONDONTWRITEBYTECODE=1
 /usr/bin/python3.11 manage.py migrate operations 0031_attendancecorrection --noinput
 /usr/bin/python3.11 manage.py migrate --check --noinput
 /usr/bin/python3.11 manage.py check --verbosity 0
'
run_backend check
[[ "$(curl -sS --max-time 9 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]]
[[ "$(curl -sS --max-time 9 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]]
echo "ATTENDANCE_MIGRATION_0031_APPLIED tag=$TAG sha=$sha utc=$(date -u +%FT%TZ)"
echo "OLD_APP_STILL_SERVING_NEW_TABLE_IS_ADDITIVE"
