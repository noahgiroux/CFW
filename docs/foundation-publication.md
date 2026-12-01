# Runner-bound foundation releases

CFW owns `cfw-foundation-v1-<manifest SHA-256>` releases. The detached
`cfw.prepared-runtime-manifest/v2`, `cfw.runtime-build/v3` evidence, prefix
archive and checksum are the original qualification outputs. The release also
includes Cage's qualification report, managed observations, public package
evidence, application run result and receipt. Legacy `cfw-runtime-v*` releases
keep their current format and workflow.

The public GitHub Releases API is the index. Every immutable release with
this tag prefix carries the same `cfw.foundation-release/v1` object in the
release body and in `cfw-foundation.json`. The object includes the existing
consumer `runtimeArtifact` profile, the archive and evidence digests, producer
revision, compatibility contract and dependency lock digests, and independent
producer, consumer and publication statuses. The profile's `runnerTarget`
contains the exact image and config, runner family and release, platform,
Windows architectures, prefix architecture and loader mode. A later foundation
for the same runner has a different manifest digest and leaves previous
releases in the index.

## Trust and publication

The workflow accepts a reviewed manifest SHA-256 from
`compat/foundation_releases.json`. Historical entries pin the Cage checkout,
run, successful qualification job and two artifact IDs. A new record for the
independent Cage maintenance workflow names `workflow: qualify-cfw-foundation.yml`
and pins the same provenance fields; give it a unique record key and an
explicit `family` field.

The verification job uses a read-only credential scoped to Cage Actions
(`CAGE_QUALIFICATION_ACTIONS_READ`), verifies the exact archived outputs and
checks anonymous access to the original OCI manifest. The producer publish
job receives only the validated files and checksums, requires repository
release immutability, and has CFW `contents: write` only. It does not extract
or execute candidate payloads. An independently installed Cage then exercises
the public release from a clean store; its acquisition receipt is separate
from the producer's publication record.

Enable immutable releases on CFW before the first publication. The workflow
checks the setting using `CFW_RELEASE_SETTINGS_READ`, which requires only
repository Administration read on CFW and does not need Actions or release
write permissions. The release job also verifies the resulting immutable flag.

### Redistribution review

The retained prefixes are **not cleared for public release**. The English
license (`1033/eula.rtf`) embedded in the pinned Microsoft .NET Framework 4.8
installer (`95889d6de3f2070c07790ad6cf2000d33d9a1bdfc6a381725ab82ab1c314fd53`)
states: “You may not … distribute Distributable Code to run on a platform other
than the Windows platform.” Microsoft's [Visual Studio redistribution
list](https://learn.microsoft.com/en-us/visualstudio/releases/2026/redistribution#net-framework-462-and-later-versions)
lists the unmodified offline installer; it is not evidence of permission to
ship installed Framework files in a Linux/Wine prefix. The prefix also
contains files extracted from Windows updates, native D3D compiler binaries,
PowerShell and its runtimes, Chocolatey and its dependencies, and third-party
tools. Review the actual archive inventory, exact source packages, notices,
source obligations and applicable grants for all included components.

A reviewed `redistribution` object must bind the original `manifestSha256`
and `archiveSha256` and identify the written grant or review in
`reviewReference`. `null` blocks publication. Changing or stripping files
changes the archive and would require a new qualification; it does not clear
the retained artifact.
