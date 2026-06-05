#!/usr/bin/env bash
# Start dedicated debug Chrome (parallel to daily Chrome).
# Chrome 148+ requires non-default user-data-dir. See references/cdp-session-attach.md

set -eo pipefail

PROFILE="${WECHAT_CDP_PROFILE:-$HOME/.wechat-mp-cdp-profile}"
PORT="${WECHAT_CDP_PORT:-9222}"

mkdir -p "$PROFILE"

echo "Starting debug Chrome (profile=$PROFILE port=$PORT)"
echo "After login at mp.weixin.qq.com, run: python wechat.py fetch"

exec "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port="${PORT}" \
  --user-data-dir="${PROFILE}" \
  "https://mp.weixin.qq.com"
