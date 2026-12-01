#!/usr/bin/env bash
# Build independent probe executables; do not use any compiler inside the tested prefix.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
output="${1:?expected a new output directory}"
mkdir "$output"
for arch in x86_64 i686; do
  "$arch-w64-mingw32-gcc" -municode -Werror -Wall -Wextra -O2 \
    "$here/runner-probe.c" -o "$output/runner-probe-$arch.exe"
done
mcs -nologo -sdk:4.5 -platform:x64 -out:"$output/ManagedProbe.exe" "$here/ManagedProbe.cs"
(cd "$output" && sha256sum *.exe > SHA256SUMS)
