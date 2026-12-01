#!/usr/bin/env bash
# Run only in a disposable Wine prefix. Each run writes a new evidence directory.
set -euo pipefail
tools="$(realpath "${1:?compiled probe directory required}")"
payload="$(realpath "${2:?extracted, lock-verified PowerShell payload required}")"
output="$(realpath -m "${3:?new evidence directory required}")"
mode="${4:-fresh}"
expected_version="${5:?expected pinned PowerShell version required}"
x11="$(realpath "$(dirname "${BASH_SOURCE[0]}")/../run-with-x11.sh")"
export WINEPREFIX="${WINEPREFIX:?a disposable prefix path is required}"
export WINEARCH=win64 WINEDEBUG=-all

mkdir "$output"
[[ -s "$payload/pwsh.exe" && -s "$payload/pwsh.runtimeconfig.json" && -s "$payload/pwsh.deps.json" ]]
(cd "$tools" && sha256sum --check SHA256SUMS) >"$output/probe-inputs.log"
{
  for program in wine wineserver wineconsole; do
    path="$(realpath "$(command -v "$program")")"
    sha256sum "$path"
  done
  sha256sum "$payload"/{pwsh.exe,hostfxr.dll,hostpolicy.dll,coreclr.dll}
} >"$output/executables.sha256"
{
  uname -sm
  for variable in DISPLAY WAYLAND_DISPLAY XDG_RUNTIME_DIR WINEARCH WINEDLLOVERRIDES PATH; do
    printf '%s=%s\n' "$variable" "${!variable-<unset>}"
  done
  wine --version
} >"$output/environment.log" 2>"$output/environment.stderr"
timeout 5 xset q >"$output/x11.stdout" 2>"$output/x11.stderr" || true

case "$mode" in
  fresh)
    [[ ! -e "$WINEPREFIX" ]]
    boot=0
    WINEDLLOVERRIDES='mscoree,mshtml=' timeout --kill-after=10s 240s bash "$x11" bash -ec \
      'timeout --kill-after=10s 120s wine wineboot --init
       timeout --kill-after=10s 90s wineserver -w' >"$output/wineboot.log" 2>&1 || boot=$?
    printf '%s\n' "$boot" >"$output/wineboot.exit"
    [[ "$boot" == 0 && -d "$WINEPREFIX/drive_c" && -f "$WINEPREFIX/system.reg" ]]
    ;;
  existing)
    [[ -d "$WINEPREFIX/drive_c" && -f "$WINEPREFIX/system.reg" ]]
    ;;
  *) exit 64 ;;
esac

# Report only selected policy, never the entire prefix or environment.
wine reg query 'HKCU\Software\Wine' /v Version >"$output/windows-version.log" 2>&1 || true
wine reg query 'HKCU\Software\Wine\AppDefaults\pwsh.exe\DllOverrides' >"$output/pwsh-policy.log" 2>&1 || true
wine reg query 'HKCU\Software\Wine\DllOverrides' >"$output/dll-overrides.log" 2>&1 || true
timeout 90 wineserver -w >"$output/before-probes-settle.log" 2>&1

probe_output="$(winepath -w "$output" 2>"$output/winepath.stderr" | tr -d '\r')"
[[ "$probe_output" =~ ^[A-Za-z]:\\ && "$probe_output" != *$'\n'* ]]
timeout 90 wineserver -w >"$output/winepath-settle.log" 2>&1
cd "$output"
mkdir pwsh
# Use only the separately extracted files. No installer or CFW policy has run
# in the fresh lane, and the existing lane never modifies a prepared payload.
cp -a --reflink=auto "$payload/." pwsh/
cp "$tools/ManagedProbe.exe" .
printf '%s\n' '<configuration><startup><supportedRuntime version="v4.0" sku=".NETFramework,Version=v4.8" /></startup></configuration>' \
  >ManagedProbe.exe.config
cp ManagedProbe.exe pwsh/ManagedProbe.dll
cp pwsh/pwsh.runtimeconfig.json pwsh/ManagedProbe.runtimeconfig.json
cp pwsh/pwsh.deps.json pwsh/ManagedProbe.deps.json
cat >probe.ps1 <<'PS1'
param([string]$Receipt, [string]$Expected)
$ErrorActionPreference = 'Stop'
[IO.File]::WriteAllText("$Receipt.entry", 'powershell-script-entry')
[Console]::Out.WriteLine('powershell-console-output')
$version = $PSVersionTable.PSVersion.ToString()
if ($version -cne $Expected) { throw "unexpected PowerShell version: $version" }
[IO.File]::WriteAllText($Receipt, $version)
exit 37
PS1

run_probe() {
  local name="$1" rc=0 settle=0
  shift
  timeout --kill-after=10s 90s "$@" >"$name.stdout" 2>"$name.stderr" || rc=$?
  timeout --kill-after=10s 60s wineserver -w >"$name.settle" 2>&1 || settle=$?
  printf '%s\t%s\t%s\n' "$name" "$rc" "$settle" >> statuses.tsv
  if [[ "$settle" != 0 ]]; then
    timeout --kill-after=5s 15s wineserver -k >>"$name.settle" 2>&1 || true
    return 1
  fi
}

native="$tools/runner-probe-x86_64.exe"
pwsh_win="$probe_output\\pwsh\\pwsh.exe"
printf 'probe\tprocess\tsettle\n' > statuses.tsv
for arch in x86_64 i686; do
  run_probe "native-$arch" wine "$tools/runner-probe-$arch.exe" native "$probe_output\\native-$arch.txt"
done
for launcher in wine wineconsole; do
  WINEDEBUG=+console run_probe "console-$launcher" "$launcher" "$native" console \
    "$probe_output\\console-$launcher.txt"
done
if [[ "$mode" == existing ]]; then
  run_probe framework wine ./ManagedProbe.exe "$probe_output\\framework.txt"
fi
DOTNET_HOST_TRACE=1 DOTNET_HOST_TRACE_VERBOSITY=4 DOTNET_HOST_TRACEFILE="$probe_output\\managed-host.log" \
  WINEDEBUG=+loaddll,+seh,+process run_probe modern wine "$native" managed "$probe_output\\modern-host.txt" \
    "$probe_output\\pwsh" "$probe_output\\pwsh\\ManagedProbe.dll" "$probe_output\\modern.txt"
for launcher in wine wineconsole; do
  lane="pwsh-$launcher"
  DOTNET_HOST_TRACE=1 DOTNET_HOST_TRACE_VERBOSITY=4 DOTNET_HOST_TRACEFILE="$probe_output\\$lane.host.log" \
  WINEDEBUG=+loaddll,+seh,+process run_probe "$lane" "$launcher" "$pwsh_win" \
      -NoLogo -NoProfile -NonInteractive -File "$probe_output\\probe.ps1" "$probe_output\\$lane.txt" "$expected_version"
done
for handles in inherited redirected; do
  lane="pwsh-child-$handles"
  child_output=-
  if [[ "$handles" == redirected ]]; then child_output="$probe_output\\$lane.child.log"; fi
  run_probe "$lane" wine "$native" child "$probe_output\\$lane.child.txt" "$child_output" \
    "$pwsh_win" -NoLogo -NoProfile -NonInteractive -File "$probe_output\\probe.ps1" "$probe_output\\$lane.txt" "$expected_version"
done
run_probe pwsh-child-version wine "$native" child "$probe_output\\pwsh-child-version.child.txt" \
  "$probe_output\\pwsh-child-version.child.log" "$pwsh_win" -NoLogo -NoProfile -NonInteractive -Version
run_probe pwsh-child-new-console wine "$native" new-console "$probe_output\\pwsh-child-new-console.child.txt" \
  "$probe_output\\pwsh-child-new-console.child.log" "$pwsh_win" -NoLogo -NoProfile -NonInteractive \
  -File "$probe_output\\probe.ps1" "$probe_output\\pwsh-child-new-console.txt" "$expected_version"
run_probe pwsh-x11 bash "$x11" wineconsole "$pwsh_win" \
  -NoLogo -NoProfile -NonInteractive -File "$probe_output\\probe.ps1" "$probe_output\\pwsh-x11.txt" "$expected_version"
for launcher in wine wineconsole; do
  lane="pwsh-terminal-$launcher"
  printf -v terminal_command '%q ' "$launcher" "$pwsh_win" -NoLogo -NoProfile -NonInteractive \
    -File "$probe_output\\probe.ps1" "$probe_output\\$lane.txt" "$expected_version"
  SHELL=/bin/bash TERM=xterm WINEDEBUG=+console run_probe "$lane" script -qefc "$terminal_command" /dev/null </dev/null
done

python3 - "$expected_version" <<'PY'
import csv
import json
from pathlib import Path
import re
import sys

expected_version = sys.argv[1]
with Path("statuses.tsv").open(newline="") as stream:
    commands = {row["probe"]: (int(row["process"]), int(row["settle"]))
                for row in csv.DictReader(stream, delimiter="\t")}

def contents(name):
    path = Path(name)
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""

checks = {}
for label, bits in (("native-x86_64", 64), ("native-i686", 32)):
    checks[label] = commands[label] == (37, 0) and contents(label + ".txt").startswith(f"native-main bits={bits} ")
if "framework" in commands:
    framework = contents("framework.txt")
    release = re.search(r"^frameworkRelease=([0-9]+)$", framework, re.MULTILINE)
    checks["framework"] = (commands["framework"] == (37, 0) and framework.startswith("managed-main\n")
                           and "clr=C:\\windows\\Microsoft.NET\\".lower() in framework.lower()
                           and release is not None and int(release[1]) >= 528040)
modern = contents("modern.txt")
checks["modern"] = (commands["modern"] == (37, 0) and modern.startswith("managed-main\n")
                    and "hostfxrReturn=0x00000025" in contents("modern-host.txt")
                    and any(line.startswith("coreclr=") and line.lower().endswith("\\coreclr.dll")
                            for line in modern.splitlines()))
for label in ("pwsh-wine", "pwsh-wineconsole", "pwsh-child-inherited", "pwsh-child-redirected",
              "pwsh-child-new-console", "pwsh-x11", "pwsh-terminal-wine", "pwsh-terminal-wineconsole"):
    child = label.startswith("pwsh-child-")
    # Record a full Windows exit separately from the launcher exit. Wineconsole
    # may report a different status; a marker alone cannot prove propagation.
    command_passed = (commands[label] == (0, 0) and "childExit=0x00000025" in contents(label + ".child.txt")
                      if child else commands[label] == (37, 0))
    checks[label] = (command_passed and contents(label + ".txt.entry") == "powershell-script-entry"
                     and contents(label + ".txt") == expected_version)
report = {label: {"status": "PASS" if passed else "FAIL", "process": commands[label][0],
                  "settle": commands[label][1]} for label, passed in checks.items()}
report.setdefault("framework", {"status": "NOT TESTED", "reason": "native .NET Framework has not been provisioned"})
Path("observations.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
PY
