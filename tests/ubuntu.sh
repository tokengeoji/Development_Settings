#!/usr/bin/env bash
# Run from the repository root, without user profiles or real provider executables.
set -euo pipefail
root=$PWD
. /etc/os-release
test "$ID" = ubuntu
echo "Ubuntu $VERSION_ID"
temp=$(mktemp -d)
trap 'python3 -c "import shutil,sys;shutil.rmtree(sys.argv[1])" "$temp"' EXIT
mkdir -p "$temp/project" "$temp/profile"
cd "$temp/project"
isolated() {
  env -i HOME="$temp/profile" PATH="$temp/profile/.local/share/devctl/bin:$temp/profile/.local/bin:/usr/bin:/bin" LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 "$@"
}
isolated git init -q -b main
isolated "$root/install.sh" --dry-run >/dev/null
isolated "$root/install.sh" --config-only --extensions >/dev/null
isolated devctl config validate
isolated devctl doctor >/dev/null
isolated "$root/install.sh" --config-only --extensions >/dev/null
test "$(grep -c '<!-- devctl:v5 -->' "$temp/profile/.codex/AGENTS.md")" = 1
test -f "$temp/profile/.gemini/config/skills/devctl-routing/SKILL.md"
echo '규칙 확인' | isolated devctl memory add --title '인계' --type decision >/dev/null
isolated devctl memory search '인계' |python3 -c 'import json,sys;assert len(json.load(sys.stdin))==1'
isolated devctl rollback >/dev/null
test ! -e "$temp/profile/.codex/AGENTS.md"
isolated "$root/devctl" restore >/dev/null
isolated devctl uninstall >/dev/null
test ! -e "$temp/profile/.local/bin/devctl"
test ! -e "$temp/profile/.gemini/config/rules/devctl.md"
echo "isolated shell install / rerun / memory / rollback / restore / uninstall passed"
