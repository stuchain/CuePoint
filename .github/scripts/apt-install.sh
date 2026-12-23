#!/usr/bin/env bash
# Install Ubuntu packages on a runner: bash .github/scripts/apt-install.sh mpv pulseaudio
#
# The package mirror sometimes serves a runner at a crawl: 72 MB once took 22 minutes instead of a
# few seconds, with no error for apt to retry on. So the download has two minutes, is started again
# on a new connection (apt goes on from what it has), and only the last try may take its time.
set -euo pipefail

sudo apt-get update
for try in 1 2 3; do
  if sudo timeout 120 apt-get install -y --no-install-recommends --download-only "$@"; then
    break
  fi
  echo "::warning::The package download was slow or failed (try $try of 3); starting it again"
done
sudo apt-get install -y --no-install-recommends "$@"
