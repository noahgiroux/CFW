"""Validate authorized Cage qualification outputs for a CFW-owned release."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from runner_identity import (
    BINDING_SCHEMA, CONTRACT_SCHEMA, HEX64, matches, read_json, require, sha256,
    validate_observation, validate_target,
)
from runtime_evidence import write_manifest

ROOT = Path(__file__).resolve().parent
CAGE = "Pelagians/Cage"
REPOSITORY = "noahgiroux/CFW"
DOWNLOADS = f"https://github.com/{REPOSITORY}/releases/download"
PROOFS = ("cfw", "cfwApplication", "cfwFoundation", "cfwPowerShell", "cfwChocolatey", "cfwSynchroX86", "cfwSynchroX64")
MANAGED = ("native-i686", "native-x86_64", "framework", "modern", "pwsh-x11")
ARCHIVE = "cfw-runtime-prefix.tar.gz"
MANIFEST = "cfw-runtime-manifest.json"
RUNTIME = "runtime.json"
RECEIPT = "receipt.json"
RECEIPT_SHA = "05a92502315de0098c70e0d877feb84f370c16670a87e76a3fb4b9181b36f1cc"


def canonical(value: dict) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def api(endpoint: str):
    return json.loads(subprocess.check_output(["gh", "api", endpoint], timeout=30))


def inputs(identity: str) -> tuple[str, dict]:
    records = read_json(ROOT / "foundation_releases.json")
    candidates = [
        (record.get("family", key), record) for key, record in records.items()
        if identity == record["manifestSha256"]
    ]
    require(len(candidates) == 1, "no unique reviewed record for the supplied foundation manifest")
    return candidates[0]


def authorize(family: str, approved: dict, downloads: Path) -> None:
    run = approved["run"]
    endpoint = f"repos/{CAGE}/actions/runs/{run}"
    record = api(endpoint)
    maintenance = approved.get("workflow") == "qualify-cfw-foundation.yml"
    expected_path = "qualify-cfw-foundation.yml" if maintenance else "containers.yml"
    allowed_events = ("schedule", "workflow_dispatch") if maintenance else ("workflow_dispatch",)
    require(record["head_sha"] == approved["checkout"] and record["event"] in allowed_events
            and record["repository"]["full_name"] == record["head_repository"]["full_name"] == CAGE
            and record["path"].split("@")[0] == f".github/workflows/{expected_path}"
            and (not maintenance or record["head_branch"] == "main")
            and record["status"] == "completed", "not an authorized completed Cage qualification run")
    jobs = api(f"{endpoint}/jobs?per_page=100")["jobs"]
    require(sum(job["name"] == approved["job"] and job["conclusion"] == "success" for job in jobs) == 1,
            "the authorized runner qualification job did not pass")
    report_name = "cfw-staging-qualification" if family == "wine-staging" else f"upstream-qualification-{family}"
    names = {
        "foundationArtifact": f"cfw-consumer-verified-foundation-{family}",
        "reportArtifact": f"cfw-maintenance-report-{family}" if maintenance else report_name,
    }
    artifacts = api(f"{endpoint}/artifacts?per_page=100")["artifacts"]
    downloads.mkdir()
    for key, name in names.items():
        found = [a for a in artifacts if a["id"] == approved[key] and a["name"] == name and not a["expired"]]
        require(len(found) == 1, f"missing authorized artifact {name}")
        path = downloads / f"{key}.zip"
        with path.open("xb") as output:
            subprocess.run(["gh", "api", f"repos/{CAGE}/actions/artifacts/{approved[key]}/zip"],
                           check=True, stdout=output, timeout=1400)
        require(found[0]["digest"] == f"sha256:{sha256(path)}", f"artifact ZIP digest mismatch: {name}")


def copy_asset(archive: ZipFile, name: str, target: Path, limit: int) -> None:
    members = [member for member in archive.infolist() if member.filename.endswith("/" + name) or member.filename == name]
    require(len(members) == 1 and 0 < members[0].file_size <= limit, f"missing, ambiguous or oversized asset: {name}")
    with archive.open(members[0]) as source, target.open("xb") as output:
        shutil.copyfileobj(source, output)


def producer_inputs(revision: str, filename: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{revision}:compat/{filename}"], cwd=ROOT, timeout=15)


def verify(family: str, approved: dict, downloads: Path, output: Path) -> dict:
    output.mkdir()
    with ZipFile(downloads / "foundationArtifact.zip") as foundation, ZipFile(downloads / "reportArtifact.zip") as report:
        copy_asset(foundation, ARCHIVE, output / ARCHIVE, 2 * 1024**3 - 1)
        for name in (MANIFEST, RUNTIME, ARCHIVE + ".sha256", RECEIPT):
            copy_asset(foundation, name, output / name, 256 * 1024)
        for name in ("qualification.json", "observations.json", "cfw-run.json", "chocolatey-package-evidence.json", "data.bin"):
            copy_asset(report, name, output / name, 256 * 1024)
    manifest = read_json(output / MANIFEST)
    evidence = read_json(output / RUNTIME)
    digest = sha256(output / MANIFEST)
    require(digest == approved["manifestSha256"], "manifest differs from the reviewed qualification identity")
    binding = manifest["runnerBinding"]
    target, observed = binding["target"], binding["observed"]
    validate_target(target)
    validate_observation(target, observed)
    require(target["family"] == family, "wrong runner family")
    require(set(observed["programs"]) == {"wine", "wineboot", "wineconsole", "winepath", "wineserver"}
            and all(matches(HEX64, program["sha256"]) for program in observed["programs"].values()),
            "runner executable identities are incomplete")
    loaders = {"x86_64-unix/ntdll.so", "x86_64-windows/ntdll.dll", "i386-windows/ntdll.dll"}
    if target["loaderMode"] == "split-unix":
        loaders.add("i386-unix/ntdll.so")
    require(set(observed["loaderModules"]) == loaders
            and all(matches(HEX64, digest) for digest in observed["loaderModules"].values()),
            "runner loader identities are incomplete")
    revision = manifest["sourceRevision"]
    require(matches(r"[0-9a-f]{40}", revision), "bad producer revision")
    subprocess.run(["git", "merge-base", "--is-ancestor", revision, "HEAD"], cwd=ROOT, check=True, timeout=15)
    lock = hashlib.sha256(producer_inputs(revision, "runtime-inputs.json")).hexdigest()
    binding_digest = hashlib.sha256(canonical(binding)).hexdigest()
    require(binding["schemaVersion"] == BINDING_SCHEMA and binding["cfwRevision"] == revision
            and binding["dependencyLockSha256"] == manifest["runtimeInputsSha256"] == lock
            and binding_digest == evidence["runnerBindingSha256"] == manifest["runnerBindingSha256"],
            "producer revision, input lock or runner binding mismatch")
    require(evidence["wine"] == {"architecture": target["prefixArchitecture"], "image": target["image"],
                                 "version": observed["wineVersion"]}
            and evidence["sessionContract"] == target["sessionContract"], "runner and producer evidence differ")
    contract = json.loads(producer_inputs(revision, "contract.json"))
    contract["schemaVersion"] = CONTRACT_SCHEMA
    contract["build"].update(wineCandidates=[target["wineVersion"]], expectedWineExecutableVersion=observed["wineVersion"],
                             runnerBindingSha256=binding_digest)
    contract["artifact"]["runtimeCompatibility"] = "exact-runner-binding"
    # Reuse the producer's existing manifest writer as a verifier; never ship the generated copy.
    with TemporaryDirectory(dir=output.parent) as directory:
        work = Path(directory)
        (work / ARCHIVE).hardlink_to(output / ARCHIVE)
        (work / "contract.json").write_bytes(canonical(contract))
        write_manifest(output / RUNTIME, work / MANIFEST, work / ARCHIVE, work / "contract.json")
        require(read_json(work / MANIFEST) == manifest
                and (work / (ARCHIVE + ".sha256")).read_bytes() == (output / (ARCHIVE + ".sha256")).read_bytes(),
                "archive or manifest differs from the canonical producer evidence")
    with tarfile.open(output / ARCHIVE, "r|gz") as prefix:
        for member in prefix:
            if member.name == "./.cfw/runtime.json":
                require(member.isfile() and member.size == (output / RUNTIME).stat().st_size
                        and prefix.extractfile(member).read() == (output / RUNTIME).read_bytes(),
                        "embedded evidence differs from the release evidence")
                break
        else:
            raise ValueError("prepared prefix has no embedded evidence")
    report = read_json(output / "qualification.json")
    require(report["cageRevision"] == approved["checkout"] and report["source"]["family"] == family
            and report["source"]["version"] == target["version"] and report["configId"] == target["configId"]
            and report["manifest"] == target["image"].split("@")[1]
            and report["cfwProducer"] == {"revision": revision, "manifestSha256": digest,
                                         "archiveSha256": manifest["archive"]["sha256"],
                                         "evidenceSha256": manifest["runtimeEvidence"]["sha256"]}
            and all(report["capabilities"][proof]["status"] == "PASS" for proof in PROOFS),
            "consumer qualification report does not pass or bind this foundation")
    observations = read_json(output / "observations.json")
    require(observations == report["cfwManagedProofs"]
            and all(observations[key] == {"status": "PASS", "process": 37, "settle": 0} for key in MANAGED),
            "required independent native and managed workload did not pass")
    run = read_json(output / "cfw-run.json")
    receipt = read_json(output / RECEIPT)
    require(run["success"] is True and run["runtimeImage"] == target["image"]
            and all(run[field] == 0 for field in ("exitCode", "taskExitCode", "containerExitCode"))
            and run["receipt"]["independentlyVerified"] is True
            and receipt == {"path": "C:/CageReceipts/verified.txt", "runId": run["executionId"],
                            "processExitCode": 0, "valid": True, "bytes": 15, "sha256": RECEIPT_SHA}
            and sha256(output / "data.bin") == RECEIPT_SHA, "application receipt mismatch")
    package = read_json(output / "chocolatey-package-evidence.json")
    require(package["status"] == "passed" and package["sourceUrl"] == "https://community.chocolatey.org/api/v2/"
            and package["returnCodes"] == {"install": 0, "query": 0, "settle": 0}
            and any(item["id"] == "7zip.install" and item["observed"] is True
                    and item["feedReceipt"]["version"] == item["version"] for item in package["requested"]),
            "public Chocolatey package was not proven")
    require("All desktop processes terminated cleanly." in run["stdout"] + run["stderr"],
            "application did not prove controlled shutdown")
    tag = "cfw-foundation-v1-" + digest
    base = f"{DOWNLOADS}/{tag}"
    entry = {
        "schemaVersion": "cfw.foundation-release/v1",
        "producerRevision": revision, "dependencyLockSha256": lock, "contractSha256": manifest["contractSha256"],
        "archiveSha256": manifest["archive"]["sha256"], "evidenceSha256": manifest["runtimeEvidence"]["sha256"],
        "qualification": {"producer": "PASS", "consumer": "PASS", "publication": "PASS"},
        "publication": {"releaseTag": tag, "qualificationRun": f"https://github.com/{CAGE}/actions/runs/{approved['run']}"},
        "profile": {
            "id": manifest["runtimeId"], "manifestSha256": digest, "manifestUrl": f"{base}/{MANIFEST}",
            "url": f"{base}/{ARCHIVE}", "evidenceUrl": f"{base}/{RUNTIME}", "wineImage": target["image"],
            "wineVersions": [observed["wineVersion"]], "sessionContract": target["sessionContract"],
            "environment": manifest["interfaces"]["environment"], "runnerTarget": target,
            "runnerBindingSha256": binding_digest,
        },
    }
    if "cfwQualificationKey" in report:
        key = report["cfwQualificationKey"]
        require(matches(HEX64, key), "invalid independent CFW qualification identity")
        entry["cfwQualificationKey"] = key
    return entry


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("download", "verify", "prepare-release"))
    parser.add_argument("identity", help="exact reviewed foundation manifest SHA-256")
    parser.add_argument("downloads", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    args = parser.parse_args()
    family, approved = inputs(args.identity)
    if args.operation == "download":
        authorize(family, approved, args.downloads)
        return
    entry = verify(family, approved, args.downloads, args.output)
    if args.operation == "prepare-release":
        approval = approved["redistribution"]
        require(isinstance(approval, dict) and approval.get("manifestSha256") == approved["manifestSha256"]
                and approval.get("archiveSha256") == entry["archiveSha256"] and bool(approval.get("reviewReference")),
                "redistribution approval is missing for this exact prepared prefix")
        entry["publication"]["redistribution"] = approval["reviewReference"]
    else:
        entry["qualification"]["publication"] = "NOT TESTED"
    (args.output / "cfw-foundation.json").write_bytes(canonical(entry))


if __name__ == "__main__":
    main()
