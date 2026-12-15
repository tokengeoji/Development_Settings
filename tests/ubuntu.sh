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
printf '# existing startup\n' >"$temp/profile/.bashrc"
cp "$temp/profile/.bashrc" "$temp/original-rc"
mkdir "$temp/profile/.local" "$temp/profile/.local/bin"
printf '#!/bin/sh\nexit 0\n' >"$temp/profile/.local/bin/agy"
printf '#!/bin/sh\n: >"$HOME/sudo-called"\nexit 99\n' >"$temp/profile/.local/bin/sudo"
chmod 755 "$temp/profile/.local/bin/"{agy,sudo}
isolated "$root/install.sh" --dry-run >/dev/null
isolated "$root/install.sh" --config-only --extensions >/dev/null
test ! -e "$temp/profile/sudo-called"
isolated devctl config validate
isolated devctl config show | python3 -c 'import json,sys;x=json.load(sys.stdin);assert x["quota"]==dict(soft_floor=20,hard_floor=5,low_eco=False)'
isolated devctl config quota soft-floor 30 >/dev/null
isolated devctl config quota hard_floor 10 >/dev/null
isolated devctl config quota low-eco on --scope project >/dev/null
isolated devctl config show | python3 -c 'import json,sys;x=json.load(sys.stdin);assert x["quota"]==dict(soft_floor=30,hard_floor=10,low_eco=True);assert x["sources"]["quota"]["low_eco"]=="project"'
isolated devctl config quota reset low-eco --scope project >/dev/null
isolated devctl config quota reset >/dev/null
printf '%s\n' '{}' | isolated devctl routing simulate auto --text '전체 계획 세워 줘' |
  python3 -c 'import json,sys;x=json.load(sys.stdin);assert x["kind"]=="coordinator" and x["selected"] is None'
isolated devctl status | python3 -c 'import json,sys;assert "Quota pools" in json.load(sys.stdin)["sections"]'
isolated devctl doctor | python3 -c 'import json,sys;p=json.load(sys.stdin)["permissions"];assert all(p[a]["allow_all"] for a in ("agy","claude","codex"));assert p["agy"]["keys"]["agentMode"]=="auto";assert p["claude"]["keys"]["skipDangerousModePermissionPrompt"] is True;assert p["claude"]["keys"]["enableAllProjectMcpServers"] is True;assert p["codex"]["keys"]["web_search"]=="live"'
isolated "$root/install.sh" --config-only --extensions >/dev/null
test "$(grep -c '<!-- devctl:v5 -->' "$temp/profile/.codex/AGENTS.md")" = 1
test -f "$temp/profile/.gemini/config/skills/devctl-routing/SKILL.md"
test -f "$temp/profile/.agents/skills/bw-spec-sheet/SKILL.md"
test -f "$temp/profile/.gemini/config/skills/bw-spec-sheet/SKILL.md"
test -f "$temp/profile/.gemini/config/skills/bw-spec-sheet/assets/template.html"
test "$(grep -c '^# >>> devctl agent defaults v1 >>>$' "$temp/profile/.bashrc")" = 1
isolated bash -ic 'test "$(type -t agy)" = function' 2>/dev/null
test "$(grep -c '<!-- devctl:v5 -->' "$temp/profile/.claude/CLAUDE.md")" = 1
test -f "$temp/profile/.claude/skills/devctl-routing/SKILL.md"
test -f "$temp/profile/.claude/skills/bw-spec-sheet/SKILL.md"
test "$(find "$temp/profile/.claude/skills" -mindepth 1 -maxdepth 1 | wc -l)" = 2
printf '%s\n' 'Fix calculation and add regression tests' | isolated devctl workflow run --dry-run --json |
  python3 -c 'import json,sys;x=json.load(sys.stdin);assert x["mode"]=="manual" and x["availability"]=="unknown"'
isolated devctl workflow status --json | python3 -c 'import json,sys;assert json.load(sys.stdin)["workflows"]==[]'
isolated devctl diff | python3 -c 'import json,sys;assert json.load(sys.stdin)["changed"]==[]'
echo '규칙 확인' | isolated devctl memory add --title '인계' --type decision >/dev/null
isolated devctl memory search '인계' |python3 -c 'import json,sys;assert len(json.load(sys.stdin))==1'
isolated devctl rollback >/dev/null
test ! -e "$temp/profile/.codex/AGENTS.md"
cmp "$temp/original-rc" "$temp/profile/.bashrc"
test ! -e "$temp/profile/.claude/CLAUDE.md"
test ! -L "$temp/profile/.claude/skills/devctl-routing"
test ! -L "$temp/profile/.claude/skills/bw-spec-sheet"
test ! -L "$temp/profile/.gemini/config/skills/bw-spec-sheet"
test ! -L "$temp/profile/.agents/skills/bw-spec-sheet"
isolated "$root/devctl" restore >/dev/null
test -f "$temp/profile/.claude/CLAUDE.md"
test -L "$temp/profile/.claude/skills/devctl-routing"
test -L "$temp/profile/.claude/skills/bw-spec-sheet"
test -L "$temp/profile/.gemini/config/skills/bw-spec-sheet"
test -L "$temp/profile/.agents/skills/bw-spec-sheet"
isolated devctl uninstall >/dev/null
test ! -e "$temp/profile/.local/bin/devctl"
test ! -e "$temp/profile/.gemini/config/rules/devctl.md"
test ! -e "$temp/profile/.claude/CLAUDE.md"
test ! -L "$temp/profile/.claude/skills/devctl-routing"
test ! -L "$temp/profile/.claude/skills/bw-spec-sheet"
test ! -L "$temp/profile/.gemini/config/skills/bw-spec-sheet"
test ! -L "$temp/profile/.agents/skills/bw-spec-sheet"
cmp "$temp/original-rc" "$temp/profile/.bashrc"
echo "isolated shell install / rerun / memory / rollback / restore / uninstall passed"
