#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
export PATH="$HOME/.local/share/devctl/bin:$HOME/.local/bin:$PATH"
for arg in "$@"; do
  if [[ $arg == --dry-run ]]; then
    echo 'Plan: check Linux, apt prerequisites, private verified tools, managed rules and selected extensions. No login or distro upgrades.'
    exit 0
  fi
done
if [[ $(uname -s) != Linux || $EUID == 0 ]]; then
  echo 'Run as your regular Linux/WSL user.' >&2
  exit 1
fi
if [[ " $* " != *" --config-only "* ]]; then
  if command -v apt-get >/dev/null; then
    sudo apt-get update
    sudo apt-get install --no-install-recommends git curl ca-certificates python3 xz-utils usbutils
  fi
  for tool in git curl python3; do command -v "$tool" >/dev/null; done
  git --version
fi
python3 -c 'import sys,tarfile; assert sys.version_info >= (3,10) and hasattr(tarfile,"data_filter")'
"$root/devctl" install "$@"
echo 'Use the following PATH in your shell profile and restart the CLI.'
echo 'export PATH="$HOME/.local/share/devctl/bin:$HOME/.local/bin:$PATH"'
echo 'Review permissions. Sign in with codex login, agy login and gh auth login when needed.'
