#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
export PATH="$HOME/.local/share/devctl/bin:$HOME/.local/bin:$PATH"
for arg in "$@"; do
  if [[ $arg == --dry-run ]]; then
    "$root/devctl" install "$@"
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
    sudo apt-get install --no-install-recommends git curl ca-certificates python3 xz-utils usbutils libsecret-tools libglib2.0-bin
  fi
  for tool in git curl python3; do command -v "$tool" >/dev/null; done
  git --version
fi
python3 -c 'import sys,tarfile; assert sys.version_info >= (3,10) and hasattr(tarfile,"data_filter")'
"$root/devctl" install "$@"
echo 'Open a fresh interactive shell, then run devctl agents status.'
echo 'To explicitly give managed executables PATH priority, use:'
echo 'export PATH="$HOME/.local/share/devctl/bin:$HOME/.local/bin:$PATH"'
if ! command -v secret-tool >/dev/null; then
  echo 'For Orca Linux desktop quota integration run: sudo apt-get install -y libsecret-tools'
  echo 'On Ubuntu, check apt indexes and universe availability if the package has no candidate.'
fi
echo 'Review permissions. Sign in with codex login, agy login, claude (first launch), and gh auth login when needed.'
