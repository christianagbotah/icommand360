#!/usr/bin/env bash
# iCommand360 only. GitHub release artifact -> checksum -> rehearsal -> atomic live switch.
set -Eeuo pipefail
umask 027
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT=/home/lightworld/webapps/cedar-command360
REPO=christianagbotah/icommand360
RUNTIME="$ROOT/runtime"
CMD="${1:-}"
TAG="${2:-}"
PLAN_SHA="${3:-}"
if [[ "$CMD" != rehearse && "$CMD" != activate && "$CMD" != prepare && "$CMD" != plan-chain && "$CMD" != apply-chain ]]; then
  echo "Usage: $0 prepare|plan-chain|apply-chain|rehearse|activate icommand360-vMAJOR.MINOR.PATCH [reviewed-plan-sha256]" >&2; exit 2
fi
if [[ ! "$TAG" =~ ^icommand360-v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "Invalid iCommand360 release tag" >&2; exit 2
fi
if [[ "$CMD" = apply-chain ]]; then
  [[ "$PLAN_SHA" =~ ^[0-9a-f]{64}$ && "$#" = 3 ]] || { echo "Exact reviewed plan digest required" >&2; exit 2; }
else
  [[ "$#" = 2 ]] || exit 2
fi
if [[ "$(id -u)" -ne 0 ]]; then echo "Root required for owned deploy lock and systemd" >&2; exit 2; fi
test -f /home/lightworld/SHARED_VPS_DEPLOYMENT_POLICY_20261121.md
exec 8>/run/lock/icommand360-deploy.lock
flock -n 8 || { echo "iCommand360 deployment already running"; exit 75; }
exec 9>/run/lock/lightworld-deploy/heavy-deploy.lock
flock -n 9 || { echo "Shared deployment lock busy; retry later"; exit 75; }
systemctl is-active --quiet cedar-command360-web.service
systemctl is-active --quiet cedar-command360-api.service
systemctl is-active --quiet cedar-command360-db.service
[[ "$(curl -sS --max-time 10 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]]
[[ "$(curl -sS --max-time 10 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]]
echo "BEFORE_DISK=$(df -P / | tail -1)"
if [[ "$(gh api "repos/$REPO/releases/tags/$TAG" --jq '.prerelease')" != false ]]; then
  echo "Refusing quarantined or prerelease GitHub runtime" >&2; exit 1
fi
asset_bytes="$(gh api "repos/$REPO/releases/tags/$TAG" --jq '[.assets[] | select(.name|startswith("icommand360-runtime-") and endswith(".tar.gz")) | .size][0]')"
if [[ ! "$asset_bytes" =~ ^[0-9]+$ ]] || (( asset_bytes < 1000 )); then
  echo "Missing valid GitHub release artifact" >&2; exit 1
fi
size_mib=$(( (asset_bytes + 1048575) / 1048576 ))
/usr/local/sbin/lightworld-vps-capacity-check artifact "$size_mib"
mkdir -p "$RUNTIME/releases"
if [[ "$CMD" = apply-chain ]]; then
  stage="$(mktemp -d /var/tmp/icommand360-chain.XXXXXXXX)"
else
  stage="$(mktemp -d "$RUNTIME/.incoming.XXXXXXXX")"
fi
cleanup(){ rm -rf -- "$stage"; }
trap cleanup EXIT
gh release download "$TAG" --repo "$REPO" --pattern "icommand360-runtime-*.tar.gz" --pattern SHA256SUMS --dir "$stage"
cd "$stage"
readarray -t bundles < <(find . -maxdepth 1 -type f -name 'icommand360-runtime-*.tar.gz' -printf '%f\n')
[[ "${#bundles[@]}" -eq 1 ]] || { echo "Exactly one runtime bundle required"; exit 1; }
bundle="${bundles[0]}"
sha="${bundle#icommand360-runtime-}"
sha="${sha%.tar.gz}"
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo "Invalid SHA"; exit 1; }
ref_json="$(gh api "repos/$REPO/git/ref/tags/$TAG")"
ref_type="$(printf '%s' "$ref_json" | python3 -c 'import json,sys;print(json.load(sys.stdin)["object"]["type"])')"
ref_sha="$(printf '%s' "$ref_json" | python3 -c 'import json,sys;print(json.load(sys.stdin)["object"]["sha"])')"
if [[ "$ref_type" = tag ]]; then
  ref_sha="$(gh api "repos/$REPO/git/tags/$ref_sha" --jq '.object.sha')"
fi
[[ "$ref_sha" = "$sha" ]] || { echo "GitHub tag SHA does not match runtime manifest"; exit 1; }
# Bind the receipt to the one archive; never interpret arbitrary receipt filenames.
checksum="$(python3 - "$bundle" <<'PYRECEIPT'
import pathlib,re,sys
receipt=pathlib.Path("SHA256SUMS").read_bytes()
match=re.fullmatch(rb"([a-f0-9]{64})  "+re.escape(sys.argv[1].encode("ascii"))+rb"\n",receipt)
if match is None:raise SystemExit("Invalid single-archive SHA256SUMS receipt")
print(match[1].decode("ascii"))
PYRECEIPT
)"
asset_digest="$(gh api "repos/$REPO/releases/tags/$TAG" | python3 -c 'import json,sys; data=json.load(sys.stdin); assert not data["draft"] and not data["prerelease"]; assets=[a for a in data["assets"] if a["name"]==sys.argv[1]]; assert len(assets)==1; print(assets[0]["digest"])' "$bundle")"
[[ "$asset_digest" = "sha256:$checksum" ]] || { echo "GitHub asset digest does not match receipt"; exit 1; }
python3 "$SCRIPT_DIR/verify-runtime-archive.py" "$bundle" "$sha" "$checksum"
release="$RUNTIME/releases/$sha"
if [[ "$CMD" = apply-chain ]]; then
  # Never execute the migration from the service-account-writable runtime tree.
  # Require prior staging, then extract a fresh verified protected copy.
  source "$SCRIPT_DIR/stage-guard.sh"
  verify_stage_target "$release"
  [[ -f "$release/.migration-stage-only" && ! -L "$release/.migration-stage-only" ]] || exit 1
  [[ "$(cat "$release/.migration-stage-only")" = "$TAG" ]] || exit 1
  python3 "$SCRIPT_DIR/verify-runtime-archive.py" "$bundle" "$sha" "$checksum" --tree "$release"
  former="$(readlink -f "$RUNTIME/current")"
  baseline="${former##*/}"
  [[ "$former" = "$RUNTIME/releases/$baseline" && "$baseline" =~ ^[0-9a-f]{40}$ ]] || exit 1
  [[ -f "$former/.github-verified" ]] || exit 1
  # Exact tagged successful publication workflow, not an arbitrary successful PR.
  gh api "repos/$REPO/actions/workflows/runtime-release.yml/runs?event=push&head_sha=$sha&status=success&per_page=100" |
    python3 -c 'import json,sys; runs=json.load(sys.stdin)["workflow_runs"]; assert any(r["head_sha"]==sys.argv[1] and r["head_branch"]==sys.argv[2] and r["event"]=="push" and r["conclusion"]=="success" for r in runs)' "$sha" "$TAG"
  protected="$stage/$sha"
  mkdir "$protected"
  tar --extract --gzip --no-same-owner --no-same-permissions --file "$bundle" --directory "$protected"
  python3 "$SCRIPT_DIR/verify-runtime-archive.py" "$bundle" "$sha" "$checksum" --tree "$protected"
  chown -hR root:lightworld "$protected"
  chmod -R g+rX,go-w "$protected"
  printf '%s\n' "$TAG" > "$protected/.migration-stage-only"
  chmod 0644 "$protected/.migration-stage-only"
  chgrp lightworld "$stage"
  chmod 0750 "$stage"
  run_chain(){
    runuser -u lightworld -- env ICOMMAND_NEXT_RELEASE="$protected" IC_APPROVED_SHA="$sha" IC_APPROVED_PLAN="$PLAN_SHA" IC_CHAIN_ACTION="$1" /bin/bash -c '
      set -Eeuo pipefail
      cd "$ICOMMAND_NEXT_RELEASE/backend"
      set -a;source /home/lightworld/webapps/cedar-command360/backend/.env;set +a
      export PYTHONPATH="$ICOMMAND_NEXT_RELEASE/python-deps"
      export PYTHONDONTWRITEBYTECODE=1
      export IC_EVIDENCE_ROOT=/home/lightworld/webapps/cedar-command360/backend/private-evidence
      if [[ "$IC_CHAIN_ACTION" = plan ]]; then
        /usr/bin/python3.11 manage.py plan_runtime_upgrade
      else
        /usr/bin/python3.11 manage.py apply_runtime_upgrade --source-sha "$IC_APPROVED_SHA" --plan-sha256 "$IC_APPROVED_PLAN"
      fi
    '
  }
  check_chain(){
    local result
    result="$(run_chain plan)"
    printf '%s\n' "$result"
    [[ "$(printf '%s\n' "$result" | grep -c '^PLAN_SHA256=')" = 1 ]]
    [[ "$(printf '%s\n' "$result" | sed -n 's/^PLAN_SHA256=//p')" = "$PLAN_SHA" ]]
    [[ "$(readlink -f "$RUNTIME/current")" = "$former" ]]
    python3 "$SCRIPT_DIR/verify-upgrade-approval.py" "$TAG" "$sha" "$baseline" "$PLAN_SHA"
  }
  check_chain
  systemctl is-active --quiet icommand360-evidence-backup.timer
  [[ "$(systemctl show icommand360-evidence-backup.service -p ActiveState --value)" = inactive ]]
  started="$(date +%s)"
  systemctl start icommand360-evidence-backup.service
  [[ "$(systemctl show icommand360-evidence-backup.service -p Result --value)" = success ]]
  [[ "$(systemctl show icommand360-evidence-backup.service -p ExecMainStatus --value)" = 0 ]]
  receipt=/home/lightworld/backups/icommand360/verified-local-snapshot.json
  [[ -f "$receipt" && ! -L "$receipt" && "$(stat -c '%u:%a' "$receipt")" = 0:600 ]]
  [[ "$(stat -c '%Y' "$receipt")" -ge "$started" ]]
  python3 "$SCRIPT_DIR/verify-runtime-archive.py" "$bundle" "$sha" "$checksum" --tree "$protected"
  check_chain
  run_chain apply
  [[ "$(readlink -f "$RUNTIME/current")" = "$former" ]]
  [[ "$(curl -sS --max-time 10 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]]
  [[ "$(curl -sS --max-time 10 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]]
  echo "INTEGRATED_CHAIN_APPLIED_OLD_APP_STILL_SERVING tag=$TAG sha=$sha"
  echo "Separate rehearsal and activation required; never reverse schema automatically."
  exit 0
fi
if [[ "$CMD" = prepare || "$CMD" = plan-chain ]]; then
  source "$SCRIPT_DIR/stage-guard.sh"
  verify_stage_target "$release"
fi
if [[ "$CMD" = plan-chain && ! -d "$release" ]]; then
  echo "Prepare the verified candidate first"; exit 1
fi
if [[ ! -e "$release" && ! -L "$release" ]]; then
  mkdir "$stage/payload"
  tar --extract --gzip --no-same-owner --no-same-permissions --file "$bundle" --directory "$stage/payload"
  python3 "$SCRIPT_DIR/verify-runtime-archive.py" "$bundle" "$sha" "$checksum" --tree "$stage/payload"
  chown -R lightworld:lightworld "$stage/payload"
  chmod -R go-w "$stage/payload"
  mv -T -- "$stage/payload" "$release"
else
  # A previous marker alone never proves the local bytes still match GitHub.
  python3 "$SCRIPT_DIR/verify-runtime-archive.py" "$bundle" "$sha" "$checksum" --tree "$release"
fi
[[ "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["source_sha"])' "$release/manifest.json")" = "$sha" ]]
if [[ "$CMD" = plan-chain ]]; then
  [[ -f "$release/.migration-stage-only" && ! -L "$release/.migration-stage-only" ]] || {
    echo "Prepare the verified candidate first"; exit 1; }
  [[ "$(cat "$release/.migration-stage-only")" = "$TAG" ]] || exit 1
  [[ "$(readlink -f "$RUNTIME/current")" != "$release" && "$(readlink -f "$RUNTIME/rollback")" != "$release" ]] || {
    echo "Refusing active or rollback runtime for integrated preflight"; exit 1; }
  [[ "$(systemctl show cedar-command360-api.service -p WorkingDirectory --value)" = "$ROOT/runtime/current/backend" ]] || exit 1
  runuser -u lightworld -- env ICOMMAND_NEXT_RELEASE="$release" /bin/bash -c '
    set -Eeuo pipefail
    cd "$ICOMMAND_NEXT_RELEASE/backend"
    set -a
    source /home/lightworld/webapps/cedar-command360/backend/.env
    set +a
    export PYTHONPATH="$ICOMMAND_NEXT_RELEASE/python-deps"
    export IC_EVIDENCE_ROOT=/home/lightworld/webapps/cedar-command360/backend/private-evidence
    export PYTHONDONTWRITEBYTECODE=1
    /usr/bin/python3.11 manage.py plan_runtime_upgrade
  '
  echo "INTEGRATED_PREFLIGHT_ONLY tag=$TAG sha=$sha"
  exit 0
fi
# Once Django runs from runtime/current, future release switches change the
# backend source as well. Rehearse exact GitHub-packaged Python dependencies,
# production database compatibility and canonical evidence vault BEFORE moving
# the shared symlink. Never apply schema migrations implicitly.
backend_managed=0
if [[ "$(systemctl show cedar-command360-api.service -p WorkingDirectory --value)" = "$ROOT/runtime/current/backend" ]]; then
  backend_managed=1
fi
if [[ "$CMD" != prepare && "$backend_managed" != 1 ]]; then
  echo "Canonical backend path required for coordinated rehearsal/activation"; exit 1
fi
if ((backend_managed)) && [[ "$CMD" != prepare ]]; then
  runuser -u lightworld -- env ICOMMAND_NEXT_RELEASE="$release" /bin/bash -c '
    set -Eeuo pipefail
    cd "$ICOMMAND_NEXT_RELEASE/backend"
    set -a
    source /home/lightworld/webapps/cedar-command360/backend/.env
    set +a
    export PYTHONPATH="$ICOMMAND_NEXT_RELEASE/python-deps"
    export IC_EVIDENCE_ROOT=/home/lightworld/webapps/cedar-command360/backend/private-evidence
    export PYTHONDONTWRITEBYTECODE=1
    /usr/bin/python3.11 manage.py check --verbosity 0
    /usr/bin/python3.11 manage.py migrate --check --noinput --verbosity 0
    /usr/bin/python3.11 - <<'"'"'PYBACKEND'"'"'
import os
from pathlib import Path
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()
from django.conf import settings
from django.db import connection
expected=Path("/home/lightworld/webapps/cedar-command360/backend/private-evidence").resolve()
if settings.IC_EVIDENCE_ROOT != expected:
    raise SystemExit("Evidence vault path changed unexpectedly")
if any((settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS,
        settings.IC_CLIENT_SERVICE_RELEASE_ENABLED,settings.IC_POST_PROOF_ENABLED,
        settings.IC_LOCAL_LOCATION_PREVIEW_ENABLED,settings.IC_TENANT_PROVISIONING_LIMITS_ENABLED,
        settings.IC_RECEIVABLE_POSTING_ENABLED,settings.IC_CONTRACT_BILLING_SCHEDULER_ENABLED,
        settings.IC_RECRUITMENT_ACTIVATION_ENABLED)):
    raise SystemExit("Reviewed private-evidence/client/post/location safety gate unexpectedly enabled")
with connection.cursor() as cursor:
    cursor.execute("SELECT 1")
    if cursor.fetchone() != (1,):
        raise SystemExit("Read-only production database test failed")
print("NEXT_GITHUB_DJANGO_RELEASE_COMPATIBLE")
PYBACKEND
  '
fi
# Run the static portal from a disposable, separately verified extraction.
# Next.js can generate route caches on GET; never run it in the immutable candidate.
smoke_root="$stage/smoke-payload"
mkdir "$smoke_root"
tar --extract --gzip --no-same-owner --no-same-permissions --file "$bundle" --directory "$smoke_root"
python3 "$SCRIPT_DIR/verify-runtime-archive.py" "$bundle" "$sha" "$checksum" --tree "$smoke_root"
chown -hR lightworld:lightworld "$smoke_root"
chmod -R go-w "$smoke_root"
chgrp lightworld "$stage"
chmod 0750 "$stage"
smoke_log="$(mktemp /tmp/icommand360-smoke.XXXXXX)"
smoke_pid=''
smoke_cleanup(){
 if [[ -n "$smoke_pid" ]]; then
   pkill -TERM -P "$smoke_pid" 2>/dev/null || true
   kill "$smoke_pid" 2>/dev/null || true
   wait "$smoke_pid" 2>/dev/null || true
 fi
 rm -f "$smoke_log"
}
trap 'smoke_cleanup; cleanup' EXIT
runuser -u lightworld -- env HOSTNAME=127.0.0.1 PORT=3159 NODE_ENV=production \
  /usr/bin/node "$smoke_root/frontend/server.js" > "$smoke_log" 2>&1 &
smoke_pid=$!
smoke_ok=0
for n in $(seq 1 16); do
 if [[ "$(curl -sS --max-time 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:3159/ 2>/dev/null || true)" = 200 ]]; then
   smoke_ok=1; break
 fi
 sleep 1
done
if [[ "$smoke_ok" != 1 ]]; then
 echo "Standalone smoke did not pass; live service is untouched" >&2; exit 1
fi
if [[ "$(curl -sS --max-time 6 -o /dev/null -w '%{http_code}' http://127.0.0.1:3159/api/v1/health/)" != 200 ]]; then
 echo "Standalone API proxy failed smoke test; refusing activation" >&2; exit 1
fi
# Stop the disposable smoke process, then recheck the real candidate before
# allowing any marker or runtime activation. Never exclude cache paths from integrity.
smoke_cleanup
smoke_pid=''
python3 "$SCRIPT_DIR/verify-runtime-archive.py" "$bundle" "$sha" "$checksum" --tree "$release"
# prepare is only for a separately-reviewed additive migration. The
# package was checksum/tag/source/frontend verified, but must NOT become
# active or be labelled fully GitHub-verified before Django schema checks.
if [[ "$CMD" = prepare ]]; then
  verify_stage_target "$release"
  printf '%s\n' "$TAG" > "$release/.migration-stage-only"
  chmod 0644 "$release/.migration-stage-only"
  echo "MIGRATION_PACKAGE_PREPARED tag=$TAG sha=$sha path=$release"
  echo "LIVE_WEB_API_DB_UNCHANGED"
  exit 0
fi
# Successful GitHub download, checksum, source identity and live-like smoke.
printf '%s\n' "$TAG" > "$release/.github-verified"
chmod 0644 "$release/.github-verified"
echo "GITHUB_HOSTED_RELEASE_RESTORED_AND_SMOKED=$TAG sha=$sha"
if [[ "$CMD" = rehearse ]]; then
 echo "REHEARSAL_COMPLETE no live switch, preserved original and new runtime"
 exit 0
fi
# Current deployments must already use coordinated stable paths. Refuse a
# legacy first-time service rewire; that needs its own reviewed procedure.
[[ "$backend_managed" = 1 ]] || { echo "Canonical backend path required"; exit 1; }
python3 "$SCRIPT_DIR/activate-runtime.py" "$sha"
echo "ACTIVE_GITHUB_RELEASE=$TAG sha=$sha"
echo "ACTIVE_GITHUB_DJANGO_AND_FRONTEND_SHA=$sha"
# The smoke and artifact directories are consumed. Do not start retention
# while the deployment wrapper still owns either maintenance lock.
smoke_cleanup
cleanup
trap - EXIT
flock -u 9
flock -u 8
if systemctl start --no-block icommand360-release-prune.service; then
  echo "RETENTION_REQUESTED inspect the project service journal for outcome"
else
  echo "ACTIVE_RELEASE_HEALTHY retention request failed; daily retry remains" >&2
fi
echo "AFTER_DISK=$(df -P / | tail -1)"
