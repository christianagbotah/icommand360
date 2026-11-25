#!/usr/bin/env bash
# Project-only bounded retention. Default is read-only. One old release/run.
set -Eeuo pipefail
ROOT=/home/lightworld/webapps/cedar-command360
RELEASES="$ROOT/runtime/releases"
MODE="${1:---dry-run}"
[[ "$MODE" = --dry-run || "$MODE" = --apply ]] || { echo "Use --dry-run or --apply"; exit 2; }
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
 [[ "$(find "$dir" -maxdepth 0 -mtime +29 -print)" = "$dir" ]] || continue
 tag="$(cat "$dir/.github-verified")"
 [[ "$tag" =~ ^icommand360-v[0-9]+\.[0-9]+\.[0-9]+$ ]] || continue
 # Refuse deletion if the immutable GitHub-hosted release is inaccessible.
 release_names="$(gh release view "$tag" --repo christianagbotah/icommand360 --json assets --jq '.assets[].name')" || continue
 grep -Fx -- "icommand360-runtime-$name.tar.gz" <<< "$release_names" >/dev/null || continue
 in_use=0
 for process in /proc/[0-9]*/cwd; do
   cwd="$(readlink -f "$process" 2>/dev/null || true)"
   if [[ "$cwd" = "$dir" || "$cwd" = "$dir/"* ]]; then in_use=1; break; fi
 done
 ((in_use==0)) || continue
 echo "ELIGIBLE old project release=$name age>30d gitHubRecoverable=true"
 if [[ "$MODE" = --apply ]]; then
   rm -rf --one-file-system -- "$dir"
   echo "DELETED one confirmed obsolete iCommand360 runtime=$name"
 else
   echo "DRY_RUN no files removed"
 fi
 exit 0
done < <(find "$RELEASES" -mindepth 1 -maxdepth 1 -type d -print0 | sort -z)
echo "No eligible old runtime releases"
