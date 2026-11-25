#!/usr/bin/env bash
# iCommand360 only. GitHub release artifact -> checksum -> rehearsal -> atomic live switch.
set -Eeuo pipefail
umask 027
ROOT=/home/lightworld/webapps/cedar-command360
REPO=christianagbotah/icommand360
RUNTIME="$ROOT/runtime"
CMD="${1:-}"
TAG="${2:-}"
if [[ "$CMD" != rehearse && "$CMD" != activate && "$CMD" != prepare ]]; then
  echo "Usage: $0 prepare|rehearse|activate icommand360-vMAJOR.MINOR.PATCH" >&2; exit 2
fi
if [[ ! "$TAG" =~ ^icommand360-v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "Invalid iCommand360 release tag" >&2; exit 2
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
stage="$(mktemp -d "$RUNTIME/.incoming.XXXXXXXX")"
cleanup(){ rm -rf -- "$stage"; }
trap cleanup EXIT
gh release download "$TAG" --repo "$REPO" --dir "$stage"
cd "$stage"
sha256sum --status -c SHA256SUMS || { echo "GitHub checksum did not match"; exit 1; }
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
python3 - "$bundle" "$sha" <<'PY'
import json, pathlib,posixpath,sys,tarfile
f, expected=sys.argv[1:]
with tarfile.open(f,"r:gz") as archive:
    names=set()
    for member in archive:
        path=pathlib.PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts or member.name in names:
            raise SystemExit("Unsafe tar entry path")
        if member.issym():
            link = member.linkname
            combined = posixpath.normpath(posixpath.join(posixpath.dirname(member.name), link))
            if (posixpath.isabs(link) or combined in (".", "..")
                or combined.startswith("../")):
                raise SystemExit("Symlink escapes release directory")
        elif not (member.isfile() or member.isdir()):
            raise SystemExit("Unexpected tar entry type")
        names.add(member.name)
    payload=json.load(archive.extractfile("manifest.json"))
    if payload.get("application")!="icommand360" or payload.get("source_sha")!=expected:
        raise SystemExit("Unexpected artifact source")
    for critical in ("frontend/server.js","backend/manage.py","backend/config/wsgi.py"):
        if critical not in names:
            raise SystemExit("Incomplete GitHub runtime")
print("RELEASE_MANIFEST_VALID",expected)
PY
release="$RUNTIME/releases/$sha"
if [[ ! -e "$release" ]]; then
  mkdir -p "$release"
  tar --extract --gzip --no-same-owner --file "$bundle" --directory "$release"
  chown -R lightworld:lightworld "$release"
  chmod -R go-w "$release"
fi
[[ "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["source_sha"])' "$release/manifest.json")" = "$sha" ]]
# Once Django runs from runtime/current, future release switches change the
# backend source as well. Rehearse exact GitHub-packaged Python dependencies,
# production database compatibility and canonical evidence vault BEFORE moving
# the shared symlink. Never apply schema migrations implicitly.
backend_managed=0
if [[ "$(systemctl show cedar-command360-api.service -p WorkingDirectory --value)" = "$ROOT/runtime/current/backend" ]]; then
  backend_managed=1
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
if settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS:
    raise SystemExit("Real-client evidence upload gate unexpectedly enabled")
with connection.cursor() as cursor:
    cursor.execute("SELECT 1")
    if cursor.fetchone() != (1,):
        raise SystemExit("Read-only production database test failed")
print("NEXT_GITHUB_DJANGO_RELEASE_COMPATIBLE")
PYBACKEND
  '
fi
# Run new static portal without touching the live 3158 port.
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
  /usr/bin/node "$release/frontend/server.js" > "$smoke_log" 2>&1 &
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
# prepare is only for a separately-reviewed additive migration. The
# package was checksum/tag/source/frontend verified, but must NOT become
# active or be labelled fully GitHub-verified before Django schema checks.
if [[ "$CMD" = prepare ]]; then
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
smoke_cleanup
smoke_pid=''
if [[ "$CMD" = rehearse ]]; then
 echo "REHEARSAL_COMPLETE no live switch, preserved original and new runtime"
 exit 0
fi
# Use one stable application path; keep all runtimes nested under it.
mkdir -p /etc/systemd/system/cedar-command360-web.service.d
dropin=/etc/systemd/system/cedar-command360-web.service.d/20-github-runtime.conf
old_link=''
if [[ -L "$RUNTIME/current" ]]; then old_link="$(readlink "$RUNTIME/current")"; fi
old_dropin="$(mktemp /tmp/icommand360-old-unit.XXXXXX)"
if [[ -f "$dropin" ]]; then cp -a "$dropin" "$old_dropin"; else : > "$old_dropin"; fi
new_link="$RUNTIME/.switch.$$"
ln -s "releases/$sha" "$new_link"
mv -Tf "$new_link" "$RUNTIME/current"
cat > "$dropin" <<'UNIT'
[Service]
WorkingDirectory=/home/lightworld/webapps/cedar-command360/runtime/current/frontend
ExecStart=
ExecStart=/usr/bin/node /home/lightworld/webapps/cedar-command360/runtime/current/frontend/server.js
Environment=HOSTNAME=127.0.0.1
Environment=PORT=3158
Environment=NODE_ENV=production
UNIT
systemctl daemon-reload
live_ok=0
if systemctl restart cedar-command360-web.service; then
 for n in $(seq 1 12); do
   if [[ "$(curl -sS --max-time 4 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/ 2>/dev/null || true)" = 200 ]]; then
     live_ok=1
     break
   fi
   sleep 2
 done
fi
# The API's active working directory is the same stable symlink. Restart it
# as part of a coordinated activation to ensure the new exact-SHA backend is
# loaded, not merely made available to future restarts.
if ((backend_managed)) && [[ "$live_ok" = 1 ]]; then
 if ! systemctl restart cedar-command360-api.service; then
   live_ok=0
 else
   api_ok=0
   for n in $(seq 1 12); do
     if [[ "$(curl -sS --max-time 4 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/ 2>/dev/null || true)" = 200 ]]; then
       api_ok=1; break
     fi
     sleep 2
   done
   if [[ "$api_ok" != 1 ]] ||
     [[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' 'https://icommand360.lightworldtech.com/api/v1/me/')" != 403 ]]; then
     live_ok=0
   fi
 fi
fi
if [[ "$live_ok" != 1 ]] || ! systemctl is-active --quiet cedar-command360-web.service; then
 echo "Live activation failed. Restoring former web/API source paths." >&2
 if [[ -n "$old_link" ]]; then
   ln -s "$old_link" "$RUNTIME/.restore.$$"
   mv -Tf "$RUNTIME/.restore.$$" "$RUNTIME/current"
 else
   rm -f "$RUNTIME/current"
 fi
 if [[ -s "$old_dropin" ]]; then cp -a "$old_dropin" "$dropin"; else rm -f "$dropin"; fi
 systemctl daemon-reload
 systemctl restart cedar-command360-web.service || true
 if ((backend_managed)); then
   systemctl restart cedar-command360-api.service || true
 fi
 rm -f "$old_dropin"
 exit 1
fi
rm -f "$old_dropin"
if [[ -n "$old_link" && "$old_link" != "releases/$sha" ]]; then
  ln -s "$old_link" "$RUNTIME/.rollback.$$"
  mv -Tf "$RUNTIME/.rollback.$$" "$RUNTIME/rollback"
fi
echo "ACTIVE_GITHUB_RELEASE=$TAG sha=$sha"
if ((backend_managed)); then
 echo "ACTIVE_GITHUB_DJANGO_AND_FRONTEND_SHA=$sha"
fi
echo "AFTER_DISK=$(df -P / | tail -1)"
echo "API_HEALTH=$(curl -sS --max-time 7 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)"
