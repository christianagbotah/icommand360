#!/usr/bin/env bash
# Bounded, iCommand360-only retirement of now-unused VPS-compiled Python deps.
# Must NOT remove protected evidence, production env, PostgreSQL, or backups.
set -Eeuo pipefail
umask 027
ROOT=/home/lightworld/webapps/cedar-command360
VENV="$ROOT/backend/.venv"
QUARANTINE="$ROOT/backend/.venv.retiring-verified"
MODE="${1:---dry-run}"
[[ "$MODE" = --dry-run || "$MODE" = --apply ]] || { echo 'Use --dry-run or --apply' >&2;exit 2; }
[[ "$(id -u)" = 0 ]] || { echo 'Run through authorized root deployment only' >&2;exit 2; }
test -f /home/lightworld/SHARED_VPS_DEPLOYMENT_POLICY_20261121.md
exec 8>/run/lock/icommand360-deploy.lock
flock -n 8 || { echo 'iCommand360 deploy busy';exit 75; }
exec 9>/run/lock/lightworld-deploy/heavy-deploy.lock
flock -n 9 || { echo 'Shared VPS deploy busy';exit 75; }
test -d "$ROOT" && test ! -L "$ROOT"
[[ -d "$VENV" && ! -L "$VENV" && ! -e "$QUARANTINE" ]] || {
 echo 'Unexpected legacy-venv directory state; refusing removal' >&2;exit 1; }
test "$(realpath -m "$VENV")" = "$VENV"
[[ -L "$ROOT/runtime/current" && -L "$ROOT/runtime/rollback" ]] || exit 1
current="$(readlink -f "$ROOT/runtime/current")"
rollback="$(readlink -f "$ROOT/runtime/rollback")"
[[ "$current" != "$rollback" ]] || exit 1
for release in "$current" "$rollback";do
 [[ "$release" = "$ROOT/runtime/releases/"* ]] || exit 1
 [[ -s "$release/.github-verified" && -s "$release/manifest.json" &&
    -s "$release/python-deps/django/__init__.py" && -s "$release/python-deps/gunicorn/__init__.py" ]] || exit 1
 sha="${release##*/}"
 [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || exit 1
 tag="$(cat "$release/.github-verified")"
 [[ "$tag" =~ ^icommand360-v[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 1
 [[ "$(gh release view "$tag" -R christianagbotah/icommand360 --json isPrerelease --jq '.isPrerelease')" = false ]] || exit 1
 release_assets="$(gh release view "$tag" -R christianagbotah/icommand360 --json assets --jq '.assets[].name')"
 grep -Fx -- "icommand360-runtime-$sha.tar.gz" <<< "$release_assets" >/dev/null || exit 1
done
test -z "$(git -C "$ROOT" -c safe.directory="$ROOT" status --porcelain --untracked-files=no)"
cmp -s "$ROOT/ops/evidence-backup.sh" /usr/local/libexec/icommand360/evidence-backup.sh || {
 echo 'Installed backup wrapper is not exactly the GitHub-reviewed version' >&2;exit 1; }
for svc in cedar-command360-api.service icommand360-controlroom-sla.service icommand360-patrol-exceptions.service icommand360-scanner-health.service;do
 if systemctl show "$svc" -p ExecStart --value | grep -Fq "$VENV";then
   echo "Active systemd command still uses legacy venv: $svc" >&2;exit 1
 fi
done
test "$(systemctl show cedar-command360-api.service -p WorkingDirectory --value)" = "$ROOT/runtime/current/backend"
for svc in cedar-command360-db.service cedar-command360-api.service cedar-command360-web.service icommand360-evidence-backup.timer;do
 systemctl is-active --quiet "$svc"
done
[[ "$(systemctl show icommand360-evidence-backup.service -p Result --value)" = success ]]
[[ "$(systemctl show icommand360-evidence-backup.service -p ExecMainStatus --value)" = 0 ]]
[[ "$(systemctl show icommand360-evidence-backup.service -p ActiveState --value)" = inactive ]]
for url in 'https://icommand360.lightworldtech.com/' 'http://127.0.0.1:8184/api/v1/health/';do
 [[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' "$url")" = 200 ]]
done
before="$(du -sxB1 "$ROOT" | cut -f1)"
venv_size="$(du -sxB1 "$VENV" | cut -f1)"
echo "BEFORE_PROJECT_BYTES=$before"
echo "LEGACY_VENV_BYTES=$venv_size"
echo "ROOT_BEFORE=$(df -B1 / | tail -1)"
if [[ "$MODE" = --dry-run ]];then
 echo "DRY_RUN: no files changed; do not delete until actual backup recovery test passes"
 exit 0
fi
# Rename first: if any independent backup validation fails, restore same bytes.
mv -T -- "$VENV" "$QUARANTINE"
restore_old_venv(){
 if [[ -d "$QUARANTINE" && ! -e "$VENV" ]];then
   mv -T -- "$QUARANTINE" "$VENV"
 fi
}
trap restore_old_venv ERR
if ! systemctl start icommand360-evidence-backup.service;then
 echo "Encrypted backup failed without legacy venv; restoring the venv" >&2
 restore_old_venv
 systemctl reset-failed icommand360-evidence-backup.service || true
 exit 1
fi
[[ "$(systemctl show icommand360-evidence-backup.service -p Result --value)" = success ]]
[[ "$(systemctl show icommand360-evidence-backup.service -p ExecMainStatus --value)" = 0 ]]
[[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]]
[[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]]
[[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/api/v1/me/)" = 403 ]]
echo 'BACKUP_ENCRYPTED_AND_RESTORE_VERIFIED_WITHOUT_LEGACY_VENV'
# Never touch the source tree, original env, private vault, database or backups.
rm -rf --one-file-system -- "$QUARANTINE"
trap - ERR
after="$(du -sxB1 "$ROOT" | cut -f1)"
echo "LEGACY_VENV_REMOVED=$VENV"
echo "AFTER_PROJECT_BYTES=$after"
echo "RECOVERED_PROJECT_BYTES=$((before-after))"
echo "ROOT_AFTER=$(df -B1 / | tail -1)"
