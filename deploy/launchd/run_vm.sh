#!/bin/bash
set -euo pipefail
cd /Volumes/work/repo/wxbot
exec /usr/bin/caffeinate -s -i /opt/homebrew/bin/tart run wxbot-sonoma
