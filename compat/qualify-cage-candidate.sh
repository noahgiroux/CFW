#!/usr/bin/env bash
# Produce CFW's normal manifest, evidence and prepared prefix on an already verified local image.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
image="${1:?expected ghcr.io/pelagians/cage-wine@sha256:...}"
version="${2:?expected wine-11.N}"
output="$(realpath -m "${3:?expected a fresh output directory}")"
[[ "$image" =~ ^ghcr\.io/pelagians/cage-wine@sha256:[a-f0-9]{64}$ ]]
[[ "$version" =~ ^wine-11\.(0|[1-9][0-9]*)$ ]]
test "$(podman image inspect --format '{{.Digest}}' "$image")" = "${image##*@}"
test "$(podman image inspect --format '{{index .Config.Labels "org.pelagian.cage.session-contract"}}' "$image")" \
    = cage.selkies-wayland/v1
mkdir "$output" "$output/tools"
revision="$(git -C "$root" rev-parse HEAD)"
epoch="$(git -C "$root" show -s --format=%ct "$revision")"
if [[ -n "${CFW_CANDIDATE_INSTALLER:-}" ]]; then
    # Allows a separate, isolated compiler job. Its exact bytes are included
    # in CFW's normal runtime evidence.
    install -m 0644 "$CFW_CANDIDATE_INSTALLER" "$output/tools/ChoCinstaller.exe"
else
    bash "$root/compat/compile-installer.sh" "$output/tools/ChoCinstaller.exe"
fi
name="cfw-candidate-$$"
trap 'podman rm --force --ignore "$name" >/dev/null 2>&1 || true' EXIT
script='set -Eeuo pipefail
unset LD_PRELOAD
export WINEPREFIX=/out/prefix CFW_BUILD_CACHE=/out/cache
if /bin/bash /src/compat/run-with-x11.sh /bin/bash /src/compat/build-runtime.sh /out; then rc=0; else rc=$?; fi
printf "%s\n" "$rc" > /out/candidate-task-exit
exit "$rc"'
encoded="$(printf '%s\n' "$script" | base64 -w0)"
timeout 95m podman run --rm --name "$name" --pull never --userns=keep-id --user 0:0 \
    --http-proxy=false --image-volume ignore --shm-size 2g --pids-limit 768 \
    -e PUID="$(id -u)" -e PGID="$(id -g)" -e "CAGE_BUILD_SCRIPT_B64=$encoded" \
    -e CFW_CANDIDATE_BUILD=1 -e "CFW_WINE_IMAGE=$image" -e "CFW_EXPECTED_WINE_VERSION=$version" \
    -e "CFW_SOURCE_REVISION=$revision" -e "SOURCE_DATE_EPOCH=$epoch" \
    -e CFW_WINE_SESSION_CONTRACT=cage.selkies-wayland/v1 -e CFW_COMPILED_INSTALLER=/out/tools/ChoCinstaller.exe \
    -v "$root:/src:ro,Z" -v "$output:/out:Z" "$image" > "$output/container.log" 2>&1
test "$(<"$output/candidate-task-exit")" = 0
test -s "$output/runtime.json" && test -s "$output/cfw-runtime-manifest.json"
