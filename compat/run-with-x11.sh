#!/usr/bin/env bash
# Wineconsole needs a working X11 connection, not just a DISPLAY variable.
set -euo pipefail
[[ "$#" -gt 0 ]]
if [[ -n "${DISPLAY:-}" ]] && timeout 5 xset q >/dev/null 2>&1; then
  printf '[cfw] using reachable X11 display %s\n' "$DISPLAY" >&2
  exec "$@"
fi
for program in xset xvfb-run Xvfb xauth; do
  if ! command -v "$program" >/dev/null; then
    printf '[cfw] no reachable X11 display and private display tool is missing: %s\n' "$program" >&2
    exit 69
  fi
done
printf '[cfw] using a private X11 display for the Wineconsole workload\n' >&2
exec xvfb-run -a -s '-screen 0 1024x768x24 -nolisten tcp' "$@"
