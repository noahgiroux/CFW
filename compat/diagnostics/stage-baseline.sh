#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
family="${1:?runner family required}"
output="$(realpath -m "${2:?new output directory required}")"
mkdir "$output"
jq -ce --arg family "$family" '.[] | select(.family == $family)' "$here/baselines.json" >"$output/baseline.json"
image="$(jq -er .image "$output/baseline.json")"
config="$(jq -er .configId "$output/baseline.json")"
release="$(jq -r '.release // empty' "$output/baseline.json")"
if [[ -z "$release" ]]; then
  podman pull "$image"
else
  archive="$output/runtime.oci.tar"
  curl --fail --location --silent --show-error --retry 3 --retry-all-errors --max-time 900 \
    -o "$archive" "https://github.com/Pelagians/Cage/releases/download/$release/runtime.oci.tar"
  printf '%s  %s\n' "$(jq -er .archiveSha256 "$output/baseline.json")" "$archive" | sha256sum --check
  podman load -i "$archive"
  podman tag "$config" "${image%@*}:cfw-diagnostic-$family"
  unlink "$archive"
fi
jq -e '
  del(.release, .archiveSha256) + {
    schemaVersion:"cfw.runner-target/v1",
    wineVersion:(.version | split("-")[0]), candidateId:.candidateId, sourceRevision:.sourceRevision,
    platform:"linux/amd64", windowsArchitectures:["pe32","amd64"], prefixArchitecture:"win64",
    loaderMode:"split-unix", sessionContract:"cage.selkies-wayland/v1"
  }' "$output/baseline.json" >"$output/target.json"
