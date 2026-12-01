# CFW runner startup diagnostics

This matrix tests the boundary from native PE execution through .NET and
PowerShell. It is not a prepared-foundation release workflow. In particular, a
fresh-prefix result does not qualify native .NET Framework, Synchro, Chocolatey,
framework/package provisioning, or Cage adoption.

## Reproduce

The host needs rootless Podman, `jq`, the Linux MinGW compilers for AMD64 and
i686, Mono's compiler and .NET Framework reference assemblies, and `msiextract`.
Use a disposable rootless store; the diagnostic container disables network
access, starts with a fresh prefix, and uses the selected image's normal Shell
entrypoint.

```bash
bash compat/diagnostics/compile.sh "$scratch/probes"
bash compat/diagnostics/stage-baseline.sh soda-experimental "$scratch/carrier"
url=$(python3 compat/runtime_inputs.py get downloads powershell url)
hash=$(python3 compat/runtime_inputs.py get downloads powershell sha256)
curl --fail --location --retry 3 --output "$scratch/pwsh.msi" "$url"
printf '%s  %s\n' "$hash" "$scratch/pwsh.msi" | sha256sum --check
mkdir "$scratch/extracted"
msiextract -C "$scratch/extracted" "$scratch/pwsh.msi"
bash compat/diagnostics/qualify.sh "$scratch/carrier/target.json" \
  "$scratch/probes" "$scratch/extracted/PowerShell/7" "$scratch/run"
```

An external build system can pass its own `cfw.runner-target/v1` file to
`qualify.sh`, or invoke the full producer with
`bash compat/qualify-cage-candidate.sh --target target.json output`.
The baseline matrix deliberately fixes five regression controls; it is not
needed to invoke a newer exact candidate. The target binds runner
family and release, underlying Wine version, OCI manifest and config, source
revision and candidate label where offered by Cage, platform, Windows
architectures, prefix and loader, and session contract. CFW adds its commit and
dependency-lock hash and independently re-observes Wine launcher, wineserver
and loader-module hashes inside the task. The presence of loader modules does
not substitute for executing both Windows architectures.

Using `--target` produces a v4 compatibility contract, v3 build evidence, and
v2 prepared-runtime manifest. The manifest is a producer candidate and must
still undergo separate Cage qualification before release. The existing
three-argument Wine producer and release workflow retain their current
contract, manifest and evidence versions.

The staged PowerShell MSI is the same input that CFW installs, extracted without
applying installer state or CFW policy. The independent managed PE invokes the
payload's hostfxr in the modern .NET case. `probe-runtime.sh` also accepts an
`existing` mode for a disposable, locally provisioned prefix; this adds a
native .NET Framework probe and proves it loaded `clr.dll`. Never reuse a prefix
on another runner.

`fresh/observations.json` records command/settlement statuses and independent
receipts. The native Windows parent logs the full 32-bit child exit status and
can redirect child output to an inheritable file, independently of Unix
stdout/stderr. Unsuffixed Wine process codes alone are not proof. HostFxr traces,
module/exception traces, Windows console observations, and Wine logs are
retained separately.

## Soda managed-startup reproducer

On the exact Soda 11.0-10 and Soda Experimental 11.0-39 manifests in
`baselines.json`, both native architectures and the independent .NET 10.0.11
application wrote their markers and exited 37. The pinned PowerShell 7.6.5 application loaded
`hostfxr`, `hostpolicy`, and CoreCLR but produced neither script marker under the
default direct Wine or Wineconsole launch. `pwsh -Version`, with a native
Windows parent and redirected handles, returned `0x80131623`
(`COR_E_FAILFAST`), reporting a `NullReferenceException` in
`Microsoft.PowerShell.ConsoleHost.Start`. The Unix low byte was 35, matching
the original Soda report. With Wineconsole, the independent Windows console
probe reached `CONOUT$` but `GetConsoleScreenBufferInfo` returned
`ERROR_INVALID_HANDLE` (6) on both Soda variants. Wine 11.0 and 11.23 could
query the screen buffer under their default Wineconsole launch. Their
redirected direct launch showed the same PowerShell exception, so the
exception does not establish a Soda-wide CLR incompatibility.

The failing session exported `DISPLAY=:1`, but `xset q` could not connect.
Running the same PowerShell script and executable through direct `wine` under a
pseudo-terminal in that disposable prefix produced both expected receipts and
propagated exit 37. Keeping `wineconsole` and supplying a private X11 display
through Xvfb also produced both receipts and exit 37. No .NET version,
PowerShell payload or registry policy was changed. The exact-candidate producer
now verifies that its display is reachable and supplies a private one when
necessary. This preserves the Wineconsole launcher for all consumers; the
finalizer, Synchro, Chocolatey package lifecycle and Cage adoption still have
their own qualification gates. See the
[hosted diagnostic evidence](https://github.com/noahgiroux/CFW/actions/runs/46580396758)
for the four completed comparisons.

After installation on Soda Experimental, the corrected Wineconsole path also
passed the PowerShell and prepared-finalizer receipts. A separate native CLR
probe reached its entrypoint and loaded the x64 .NET Framework `clr.dll`.
Chocolatey 2.7.4 exited normally, but its strict version check initially
mixed the wineserver startup banner with the version line. A controlled
query returned `2.7.4` on stdout, the banner on stderr and a separate successful
wineserver settlement. CFW now records all three separately and still
requires exactly one version line.

The Synchro PE32 and AMD64 probes exercise a script file rather than an
inline command. On Soda Experimental, direct `wineconsole` execution of the
locked wrappers on private X11 passed the CFW profile receipt and propagated
exit 37 for both architectures. Local package operations exclude proxy
variables: native .NET can expose both `NO_PROXY` and `no_proxy` from the host,
and Chocolatey's case-insensitive environment dictionary rejects the pair.

| Runner | Native AMD64 / PE32 | Independent modern .NET | PowerShell with verified X11 | Foundation and Cage |
|---|---|---|---|---|
| Wine 11.0 | PASS | PASS | PASS | Existing qualified foundation |
| Wine Development 11.23 | PASS | PASS | PASS | Existing candidate qualification |
| Soda 11.0-10 | PASS | PASS | PASS | Full qualification pending |
| Soda Experimental 11.0-39 | PASS | PASS | PASS | Full qualification pending |
| Wine Staging 11.10 | NOT TESTED | NOT TESTED | NOT TESTED | Exact identity verified; initial Wineboot blocked |

## Repository boundary

CFW owns the input lock, prefix construction, managed/runtime probes and
foundation packaging. Cage owns OCI acquisition and verification, the runner
definition passed across that boundary, and the independent application
consumption proof. The diagnostic interface takes data files, binaries and
output paths explicitly. A later repository merger can move CFW into a
foundation directory without making the producer depend on a Cage source-tree
layout or changing the consumer's artifact trust model.
