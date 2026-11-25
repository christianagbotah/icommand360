#!/usr/bin/env bash
# One-time bounded cleanup: only known generated frontend build and node_modules.
set -Eeuo pipefail
umask 027
ROOT=/home/lightworld/webapps/cedar-command360
MODE="${1:---dry-run}"
[[ "$MODE" = --dry-run || "$MODE" = --apply ]] || exit 2
[[ "$(id -u)" = 0 ]] || { echo "Root required"; exit 2; }
exec 8>/run/lock/icommand360-deploy.lock
flock -n 8 || { echo "Project deployment locked"; exit 75; }
exec 9>/run/lock/lightworld-deploy/heavy-deploy.lock
flock -n 9 || { echo "Shared deployment locked"; exit 75; }
[[ -d "$ROOT" && ! -L "$ROOT" ]] || exit 1
[[ -L "$ROOT/runtime/current" && -L "$ROOT/runtime/rollback" ]] || {
 echo "Two GitHub runtime releases are mandatory for irreversible cache cleanup"; exit 1; }
current="$(readlink -f "$ROOT/runtime/current")"
rollback="$(readlink -f "$ROOT/runtime/rollback")"
[[ "$current" != "$rollback" ]] || exit 1
for dir in "$current" "$rollback"; do
 [[ "$dir" = "$ROOT/runtime/releases/"* ]] || exit 1
 [[ -f "$dir/.github-verified" && -s "$dir/manifest.json" ]] || exit 1
 sha="${dir##*/}"
 [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || exit 1
 tag="$(cat "$dir/.github-verified")"
 release_assets="$(gh release view "$tag" -R christianagbotah/icommand360 --json assets --jq '.assets[].name')"
 grep -Fx -- "icommand360-runtime-$sha.tar.gz" <<< "$release_assets" >/dev/null || exit 1
done
systemctl is-active --quiet cedar-command360-web.service
systemctl is-active --quiet cedar-command360-api.service
systemctl is-active --quiet cedar-command360-db.service
systemctl show cedar-command360-web.service -p ExecStart --value | grep -Fq "$ROOT/runtime/current/frontend/server.js" || {
 echo "Live Next still uses source node_modules; refusing cleanup"; exit 1; }
# Refuse if any lingering legacy frontend Next process references node_modules.
if ps -eo args= | grep -E '[n]ext/dist/bin/next (start|build)|[n]ext build' | grep -F "$ROOT/frontend" >/dev/null; then
 echo "Legacy or building Next process still references development frontend"; exit 1
fi
test -z "$(git -C "$ROOT" -c safe.directory="$ROOT" status --porcelain --untracked-files=no)"
[[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]]
[[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]]
echo "BEFORE_ROOT_DISK=$(df -B1 / | tail -1)"
echo "BEFORE_PROJECT_BYTES=$(du -sxB1 "$ROOT" | cut -f1)"
for known in "$ROOT/frontend/node_modules" "$ROOT/frontend/.next"; do
 if [[ -d "$known" && ! -L "$known" ]]; then
   echo "GENERATED_CANDIDATE=$(du -sB1 "$known")"
   if [[ "$MODE" = --apply ]]; then
     rm -rf --one-file-system -- "$known"
     echo "REMOVED_GENERATED_DIRECTORY=$known"
   fi
 fi
done
if [[ "$MODE" = --apply ]]; then
 systemctl is-active --quiet cedar-command360-web.service
 systemctl is-active --quiet cedar-command360-api.service
 [[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]]
 [[ "$(curl -sS --max-time 8 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]]
fi
echo "AFTER_ROOT_DISK=$(df -B1 / | tail -1)"
echo "AFTER_PROJECT_BYTES=$(du -sxB1 "$ROOT" | cut -f1)"
