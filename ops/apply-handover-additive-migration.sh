#!/usr/bin/env bash
# iCommand360: explicitly gated, pinned, additive PostgreSQL migrations 0034–0039.
# No application service is switched by this helper.
set -Eeuo pipefail
umask 027
ROOT=/home/lightworld/webapps/cedar-command360
CMD="${1:-}"
TAG="${2:-}"
TARGET="${3:-}"
case "$TARGET" in
 0034_handover_reminder) PREVIOUS=0033_handover_followup_policy; PINNED_BLOB=0c56d2444b98755282dca7f288817ff98a375fd1 ;;
 0035_handover_escalation) PREVIOUS=0034_handover_reminder; PINNED_BLOB=be1b2cada9bd1651fc813da904f8f474431e6628 ;;
 0036_handover_client_submission) PREVIOUS=0035_handover_escalation; PINNED_BLOB=b55473addae1335506f05d347967bb66bf3a0918 ;;
 0037_equipment_custody) PREVIOUS=0036_handover_client_submission; PINNED_BLOB=72f2baf949d99fbb7b76651a831c5839ddd7df06 ;;
 0038_equipment_recovery) PREVIOUS=0037_equipment_custody; PINNED_BLOB=97dd0be816cc25b257f5d038704a187d4bce89da ;;
 0039_offline_duty_receipt) PREVIOUS=0038_equipment_recovery; PINNED_BLOB=78f0c227dca40a54b5df0a6e2a05e039d48d4e19 ;;
 0040_shift_staffing_target) PREVIOUS=0039_offline_duty_receipt; PINNED_BLOB=35774cc828d931acf6c2db912c907f4aa0abed6a ;;
 0041_contract_response_target) PREVIOUS=0040_shift_staffing_target; PINNED_BLOB=fce1f7aa32ea95041bf481815237e615f199e494 ;;
 0042_workforce_review) PREVIOUS=0041_contract_response_target; PINNED_BLOB=9bfa1cfea05544c8e2e51d2ba2403628692420ca ;;
 0043_scan_checkpoint) PREVIOUS=0042_workforce_review; PINNED_BLOB=828d0c4491c9d3654193f8e6ac953166e652ebe9 ;;
 0044_customer_credit_proposal) PREVIOUS=0043_scan_checkpoint; PINNED_BLOB=9e95779d4821c2a32465ca9dc3c689457868b64a ;;
 0045_payroll_adjustment_proposal) PREVIOUS=0044_customer_credit_proposal; PINNED_BLOB=7fab49bdd2bebecbe0e87a75c7dd21405e8c7c31 ;;
 0046_tenant_plan_proposal) PREVIOUS=0045_payroll_adjustment_proposal; PINNED_BLOB=c668998518e492b0f166d61e062fb33e5a9c8534 ;;
 0047_post_proof) PREVIOUS=0046_tenant_plan_proposal; PINNED_BLOB=b4ee9d08248c48b81ef0e5e6649771603fb07e87 ;;
 0048_client_service_release) PREVIOUS=0047_post_proof; PINNED_BLOB=6d721b57c33ec27c22674631e1c63e56a7804f00 ;;
 0049_site_location_policy) PREVIOUS=0048_client_service_release; PINNED_BLOB=056e064fdcbb84791bbe71f4cf4c6e7c80f806c8 ;;
 0050_payroll_release_review) PREVIOUS=0049_site_location_policy; PINNED_BLOB=e562d958e5e61fc3aada2c3ebe8b8cb421e941c3 ;;
 *) echo "Unsupported reviewed migration target" >&2; exit 2 ;;
esac
[[ "$CMD" = --check || "$CMD" = --apply ]] || {
 echo 'Usage: apply-handover-additive-migration.sh --check|--apply icommand360-v0.4.N TARGET' >&2;exit 2; }
[[ "$TAG" =~ ^icommand360-v0\.4\.[0-9]+$ ]] || {
 echo 'Only reviewed handover release 0.4.x is eligible' >&2;exit 2; }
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
[[ -s "$RELEASE/python-deps/django/__init__.py" && -s "$RELEASE/backend/operations/migrations/$TARGET.py" ]] || exit 1
# The staged migration itself must match the exact tag Git blob, not just a marker.
migration_path="backend/operations/migrations/$TARGET.py"
expected_blob="$(gh api "repos/christianagbotah/icommand360/contents/$migration_path?ref=$sha" --jq .sha)"
[[ "$expected_blob" = "$PINNED_BLOB" ]] || { echo "Migration source differs from the independently reviewed blob" >&2; exit 1; }
[[ "$(git hash-object "$RELEASE/$migration_path")" = "$expected_blob" ]]
[[ "$(systemctl show cedar-command360-api.service -p WorkingDirectory --value)" = "$ROOT/runtime/current/backend" ]] || exit 1

run_backend(){
 runuser -u lightworld -- env IC_MIGRATION_RELEASE="$RELEASE" \
  IC_MIGRATION_MODE="$1" IC_MIGRATION_TARGET="$TARGET" IC_MIGRATION_PREVIOUS="$PREVIOUS" /bin/bash -c '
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
target=os.environ["IC_MIGRATION_TARGET"]
previous=os.environ["IC_MIGRATION_PREVIOUS"]
mig=importlib.import_module("operations.migrations."+target)
operations=mig.Migration.operations
assert connection.vendor == "postgresql", "Production migration requires PostgreSQL"
assert ("operations",previous) in mig.Migration.dependencies
expected={
 "0034_handover_reminder": [("CreateModel","HandoverReminder")],
 "0035_handover_escalation": [("CreateModel","HandoverEscalation")],
 "0036_handover_client_submission": [("AddField","shifthandover.client_submission_id"),("AddConstraint","shifthandover.handover_client_submission_once")],
 "0037_equipment_custody": [("CreateModel","SiteEquipment"),("CreateModel","EquipmentReconciliation")],
 "0038_equipment_recovery": [("AddField","siteequipment.retired"),("CreateModel","EquipmentRecovery")],
 "0039_offline_duty_receipt": [("CreateModel","OfflineDutyReceipt")],
 "0040_shift_staffing_target": [("CreateModel","ShiftStaffingTarget")],
 "0041_contract_response_target": [("CreateModel","ContractResponseTarget")],
 "0042_workforce_review": [("CreateModel","StaffCredential"),("CreateModel","StaffLeaveReview")],
 "0043_scan_checkpoint": [("CreateModel","ScanCheckpoint")],
 "0044_customer_credit_proposal": [("CreateModel","CustomerCreditProposal")],
 "0045_payroll_adjustment_proposal": [("CreateModel","PayrollAdjustmentProposal")],
 "0046_tenant_plan_proposal": [("CreateModel","TenantPlanProposal")],
 "0047_post_proof": [("CreateModel","PostVerifierDevice"),("CreateModel","PostProofChallenge")],
 "0048_client_service_release": [("CreateModel","ClientServiceRelease")],
 "0049_site_location_policy": [("CreateModel","SiteLocationPolicy")],
 "0050_payroll_release_review": [("CreateModel","PayrollReleaseReview")],
}
actual=[]
for op in operations:
    if type(op) is migrations.CreateModel:
        actual.append(("CreateModel",op.name))
    elif type(op) is migrations.AddField:
        actual.append(("AddField",op.model_name+"."+op.name))
        if op.name=="client_submission_id":
            assert type(op.field).__name__=="UUIDField" and op.field.null
        elif op.name=="retired":
            assert type(op.field).__name__=="BooleanField" and op.field.db_default is False
        else:
            raise AssertionError("Unexpected field")
    elif type(op) is migrations.AddConstraint:
        actual.append(("AddConstraint",op.model_name+"."+op.constraint.name))
    else:
        raise AssertionError("Non-additive migration operation")
assert actual==expected[target], "Migration operations do not match the approved allow-list"
assert settings.IC_EVIDENCE_ROOT == Path("/home/lightworld/webapps/cedar-command360/backend/private-evidence").resolve()
assert not settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS
executor=MigrationExecutor(connection)
loader=executor.loader
applied=MigrationRecorder(connection).applied_migrations()
assert ("operations",previous) in applied, "Previous migration must already be applied"
node=("operations",target)
assert node in loader.graph.nodes
assert node in loader.graph.leaf_nodes("operations"), "Target must be operations leaf"
plan=executor.migration_plan(loader.graph.leaf_nodes())
unexpected=[(m.app_label,m.name) for m,backwards in plan if (m.app_label,m.name)!=node or backwards]
assert not unexpected, "Migration graph contains unrelated/unexpected operations"
already=node in applied
print("ADDITIVE_MIGRATION_PLAN_CHECK_OK previous="+previous+" target="+target+" state="+("applied" if already else "pending"))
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
echo "HANDOVER_MIGRATION_PREBACKUP_START utc=$(date -u +%FT%TZ)"
systemctl start icommand360-evidence-backup.service
[[ "$(systemctl show icommand360-evidence-backup.service -p Result --value)" = success ]]
[[ "$(systemctl show icommand360-evidence-backup.service -p ExecMainStatus --value)" = 0 ]]
echo "ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED_BEFORE_MIGRATION"
run_backend check
[[ "$(git hash-object "$RELEASE/$migration_path")" = "$expected_blob" ]]
# Additive-only migration from exactly the restored and checksum-validated
# GitHub artifact. Nothing is applied to finance/payroll or evidence.
runuser -u lightworld -- env IC_MIGRATION_RELEASE="$RELEASE" IC_MIGRATION_TARGET="$TARGET" /bin/bash -c '
 set -Eeuo pipefail
 cd "$IC_MIGRATION_RELEASE/backend"
 set -a;source /home/lightworld/webapps/cedar-command360/backend/.env;set +a
 export PYTHONPATH="$IC_MIGRATION_RELEASE/python-deps"
 export IC_EVIDENCE_ROOT=/home/lightworld/webapps/cedar-command360/backend/private-evidence
 export PYTHONDONTWRITEBYTECODE=1
 /usr/bin/python3.11 manage.py migrate operations "$IC_MIGRATION_TARGET" --noinput
 /usr/bin/python3.11 manage.py migrate --check --noinput
 /usr/bin/python3.11 manage.py check --verbosity 0
'
run_backend check
[[ "$(curl -sS --max-time 9 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]]
[[ "$(curl -sS --max-time 9 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]]
echo "HANDOVER_ADDITIVE_MIGRATION_APPLIED target=$TARGET tag=$TAG sha=$sha utc=$(date -u +%FT%TZ)"
echo "OLD_APP_STILL_SERVING_AFTER_ADDITIVE_MIGRATION"
