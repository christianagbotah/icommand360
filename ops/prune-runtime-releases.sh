#!/usr/bin/env bash
# Project-only bounded retention. Default is read-only. One old release/run.
set -Eeuo pipefail
ROOT=/home/lightworld/webapps/cedar-command360
RELEASES="$ROOT/runtime/releases"
MODE="${1:---dry-run}"
case "$MODE" in
 --dry-run|--apply|--dry-run-superseded|--apply-superseded) ;;
 *) echo "Use --dry-run, --apply, --dry-run-superseded or --apply-superseded"; exit 2 ;;
esac
SUPERSEDED=0
[[ "$MODE" = *superseded ]] && SUPERSEDED=1
[[ "$(id -u)" = 0 ]] || { echo "Root needed for protected deploy lock"; exit 2; }
exec 8>/run/lock/icommand360-deploy.lock
flock -n 8 || { echo "iCommand360 deploy in progress; skip prune"; exit 0; }
exec 9>/run/lock/lightworld-deploy/heavy-deploy.lock
flock -n 9 || { echo "Shared deploy in progress; skip prune"; exit 0; }
[[ -d "$RELEASES" ]] || { echo "No GitHub release directory"; exit 0; }
[[ -L "$ROOT/runtime/current" && -L "$ROOT/runtime/rollback" ]] || {
 echo "Active and verified rollback releases required; skip"; exit 0; }
active="$(readlink -f "$ROOT/runtime/current")"
rollback="$(readlink -f "$ROOT/runtime/rollback")"
[[ "$active" != "$rollback" && -f "$active/manifest.json" && -f "$rollback/manifest.json" ]] || exit 1
# Early retirement is a one-time, explicit exception for obsolete FRONTEND-ONLY
# packages after BOTH current and rollback have complete Python runtime packs.
if (( SUPERSEDED )); then
 for protected in "$active" "$rollback"; do
   [[ "$protected" = "$RELEASES/"* ]] || exit 1
   [[ -s "$protected/.github-verified" &&
      -f "$protected/python-deps/django/__init__.py" &&
      -f "$protected/python-deps/gunicorn/__init__.py" ]] || {
     echo "Refusing early cleanup: two full GitHub web+Python releases required";exit 1; }
 done
 [[ "$(systemctl show cedar-command360-api.service -p WorkingDirectory --value)" = "$ROOT/runtime/current/backend" ]] || exit 1
 for unit in cedar-command360-web.service cedar-command360-api.service cedar-command360-db.service icommand360-evidence-backup.timer;do
   systemctl is-active --quiet "$unit" || exit 1
 done
 [[ "$(systemctl show icommand360-evidence-backup.service -p Result --value)" = success ]] || exit 1
 [[ "$(systemctl show icommand360-evidence-backup.service -p ExecMainStatus --value)" = 0 ]] || exit 1
 [[ "$(curl -sS --max-time 9 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]] || exit 1
 [[ "$(curl -sS --max-time 9 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]] || exit 1
fi
count=0
while IFS= read -r -d '' dir; do
 count=$((count+1))
done < <(find "$RELEASES" -mindepth 1 -maxdepth 1 -type d -print0)
(( count > 2 )) || { echo "Only active+rollback retained"; exit 0; }
while IFS= read -r -d '' dir; do
 [[ "$dir" != "$active" && "$dir" != "$rollback" ]] || continue
 name="$(basename "$dir")"
 [[ "$name" =~ ^[0-9a-f]{40}$ ]] || continue
 [[ -f "$dir/manifest.json" && -f "$dir/.github-verified" ]] || continue
 if ((SUPERSEDED)); then
   # The only early-retired type is a GitHub-verified frontend-only release.
   # Never retire any Django-capable package, irrespective of age or version.
   [[ ! -e "$dir/python-deps" ]] || continue
   [[ "$(python3 - "$dir/manifest.json" "$name" <<'PYJSON'
import json,sys
j=json.load(open(sys.argv[1]))
print("true" if j.get("application")=="icommand360" and
      j.get("source_sha")==sys.argv[2] and
      not j.get("python_dependencies") and
      j.get("frontend_entry")=="frontend/server.js" else "false")
PYJSON
)" = true ]] || continue
   # A release cannot contain private data, local backups, credentials or
   # unexpected top-level files: fail closed rather than deleting user work.
   unsafe="$(find "$dir" -type f \( -name '.env' -o -name '*.sqlite3' -o -name '*.pem' -o -name '*.key' -o -name '*.pfx' \) -print -quit)"
   [[ -z "$unsafe" ]] || continue
   extra="$(find "$dir" -mindepth 1 -maxdepth 1 ! -name frontend ! -name backend ! -name manifest.json ! -name .github-verified -print -quit)"
   [[ -z "$extra" ]] || continue
 else
   [[ "$(find "$dir" -maxdepth 0 -mtime +29 -print)" = "$dir" ]] || continue
 fi
 tag="$(cat "$dir/.github-verified")"
 [[ "$tag" =~ ^icommand360-v[0-9]+\.[0-9]+\.[0-9]+$ ]] || continue
 # Refuse deletion if the immutable GitHub-hosted release is inaccessible.
 release_names="$(gh release view "$tag" --repo christianagbotah/icommand360 --json assets --jq '.assets[].name')" || continue
 grep -Fx -- "icommand360-runtime-$name.tar.gz" <<< "$release_names" >/dev/null || continue
 grep -Fx -- "SHA256SUMS" <<< "$release_names" >/dev/null || continue
 if ((SUPERSEDED));then
   [[ "$(gh release view "$tag" --repo christianagbotah/icommand360 --json isPrerelease --jq '.isPrerelease')" = false ]] || continue
 fi
 in_use=0
 for process in /proc/[0-9]*/cwd; do
   cwd="$(readlink -f "$process" 2>/dev/null || true)"
   if [[ "$cwd" = "$dir" || "$cwd" = "$dir/"* ]]; then in_use=1; break; fi
 done
 ((in_use==0)) || continue
 # Protect live processes even if a service uses an absolute release path.
 if ps -eo args= | grep -F -- "$dir/" | grep -v 'grep -F' >/dev/null;then
   echo "IN_USE by command line; refusing $name"
   continue
 fi
 echo "ELIGIBLE old project release=$name type=$([[ "$SUPERSEDED" = 1 ]] && echo superseded-frontend-only || echo aged) githubRecoverable=true"
 if [[ "$MODE" = --apply || "$MODE" = --apply-superseded ]]; then
   before="$(df -B1 / | awk 'NR==2{print $3}')"
   bytes="$(du -sxB1 "$dir" | cut -f1)"
   rm -rf --one-file-system -- "$dir"
   after="$(df -B1 / | awk 'NR==2{print $3}')"
   echo "DELETED one verified obsolete iCommand360 runtime=$name bytes_of_dir=$bytes root_bytes_recovered=$((before-after))"
   systemctl is-active --quiet cedar-command360-web.service
   systemctl is-active --quiet cedar-command360-api.service
   [[ "$(curl -sS --max-time 9 -o /dev/null -w '%{http_code}' https://icommand360.lightworldtech.com/)" = 200 ]]
   [[ "$(curl -sS --max-time 9 -o /dev/null -w '%{http_code}' http://127.0.0.1:8184/api/v1/health/)" = 200 ]]
 else
   echo "DRY_RUN no files removed"
 fi
 exit 0
done < <(find "$RELEASES" -mindepth 1 -maxdepth 1 -type d -print0 | sort -z)
echo "No eligible old runtime releases"
