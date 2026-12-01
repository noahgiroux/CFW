#!/usr/bin/env bash
# Run diagnostics on a locally available, exact runner image in rootless Podman.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
target="$(realpath "${1:?runner target JSON required}")"
tools="$(realpath "${2:?compiled probes required}")"
payload="$(realpath "${3:?lock-verified extracted PowerShell payload required}")"
output="$(realpath -m "${4:?new output directory required}")"
prepared="${5:-}"
[[ "$(podman info --format '{{.Host.Security.Rootless}}')" == true ]]
mkdir "$output"
python3 "$root/compat/runner_identity.py" bind "$target" >"$output/runner-binding.json"
revision="$(git -C "$root" rev-parse HEAD)"
config="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["target"]["configId"])' \
  "$output/runner-binding.json")"
version="$(python3 "$root/compat/runtime_inputs.py" get versions powershell)"
prefix_args=(-e WINEPREFIX=/out/prefix)
mode=fresh
if [[ -n "$prepared" ]]; then
  prepared="$(realpath "$prepared")"
  cmp "$prepared/runner-binding.json" "$output/runner-binding.json"
  test -s "$prepared/cfw-runtime-manifest.json"
  test -d "$prepared/prefix/drive_c"
  prefix_args=(-v "$prepared/prefix:/test-prefix:Z" -e WINEPREFIX=/test-prefix)
  mode=existing
fi
script='set -euo pipefail
unset LD_PRELOAD WINEDLLOVERRIDES
python3 /src/compat/runner_identity.py verify /runner-binding.json "$CFW_SOURCE_REVISION"
exec bash /src/compat/diagnostics/probe-runtime.sh /tools /payload /out/observations "$CFW_DIAGNOSTIC_MODE" "$CFW_DIAGNOSTIC_POWERSHELL"'
encoded="$(printf '%s\n' "$script" | base64 -w0)"
name="cfw-runner-probe-$$"
trap 'podman rm --force --ignore "$name" >/dev/null 2>&1 || true' EXIT
timeout --kill-after=15s 16m podman run --rm --name "$name" --pull never --network none \
  --userns=keep-id --user 0:0 --image-volume ignore --shm-size 2g --pids-limit 768 \
  -e PUID="$(id -u)" -e PGID="$(id -g)" -e "CAGE_BUILD_SCRIPT_B64=$encoded" \
  -e "CFW_SOURCE_REVISION=$revision" -e "CFW_DIAGNOSTIC_POWERSHELL=$version" \
  -e "CFW_DIAGNOSTIC_MODE=$mode" "${prefix_args[@]}" \
  -v "$root:/src:ro,z" -v "$tools:/tools:ro,z" -v "$payload:/payload:ro,z" \
  -v "$output:/out:Z" -v "$output/runner-binding.json:/runner-binding.json:ro,Z" \
  "$config" >"$output/container.log" 2>&1
test -s "$output/observations/observations.json"
