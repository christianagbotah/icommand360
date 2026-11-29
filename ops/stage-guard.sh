# Protect active and rollback targets from migration staging, including aliases.
# Missing or invalid protected pointers must fail closed, not be treated as free paths.
verify_stage_target() {
  local candidate="$1" active rollback protected
  [[ -d "$RUNTIME/releases" && ! -L "$RUNTIME" && ! -L "$RUNTIME/releases" ]] || {
    echo "Invalid runtime release directory" >&2; return 1; }
  for protected in current rollback; do
    [[ -L "$RUNTIME/$protected" ]] || { echo "Missing protected $protected pointer" >&2; return 1; }
    local resolved
    resolved="$(readlink -e -- "$RUNTIME/$protected")" || return 1
    [[ "$resolved" =~ ^"$RUNTIME/releases/"[0-9a-f]{40}$ && -d "$resolved" ]] || {
      echo "Invalid protected $protected release" >&2; return 1; }
    case "$protected" in
      current) active="$resolved" ;;
      rollback) rollback="$resolved" ;;
    esac
  done
  [[ "$candidate" =~ ^"$RUNTIME/releases/"[0-9a-f]{40}$ && ! -L "$candidate" ]] || {
    echo "Invalid candidate staging path" >&2; return 1; }
  [[ "$candidate" != "$active" && "$candidate" != "$rollback" ]] || {
    echo "Refusing migration staging of an active or rollback release" >&2; return 1; }
  [[ ! -e "$candidate/.github-verified" && ! -L "$candidate/.github-verified" ]] || {
    echo "Refusing migration staging of an already verified release" >&2; return 1; }
}
