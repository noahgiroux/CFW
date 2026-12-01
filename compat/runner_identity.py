#!/usr/bin/env python3
"""Bind an explicit Cage runner target to OCI and executable identities."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess

TARGET_SCHEMA = "cfw.runner-target/v1"
BINDING_SCHEMA = "cfw.runner-binding/v1"
CONTRACT_SCHEMA = "cfw.compatibility-contract/v4"
SESSION = "cage.selkies-wayland/v1"
HEX64 = r"[a-f0-9]{64}"
WINE_VERSION = r"[1-9][0-9]*\.(?:0|[1-9][0-9]*)"
PROFILES = {
    "wine": ("cage-wine", "winehq", WINE_VERSION),
    "wine-development": ("cage-wine", "winehq", WINE_VERSION),
    "wine-staging": ("cage-wine-staging", "winehq-staging", WINE_VERSION),
    "soda": ("cage-wine", "bottles", WINE_VERSION + r"-[1-9][0-9]*"),
    "soda-experimental": ("cage-wine", "bottles", WINE_VERSION + r"-[1-9][0-9]*"),
}
TARGET_FIELDS = {
    "schemaVersion", "family", "version", "wineVersion", "sourceRevision", "candidateId",
    "image", "configId", "platform", "windowsArchitectures", "prefixArchitecture",
    "loaderMode", "sessionContract", "profile",
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def matches(expression: str, value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(expression, value) is not None


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path: Path) -> dict:
    result = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(result, dict), "runner record must be an object")
    return result


def validate_target(target: dict) -> None:
    require(set(target) == TARGET_FIELDS and target["schemaVersion"] == TARGET_SCHEMA,
            "unknown runner target schema or fields")
    family = target["family"]
    require(isinstance(family, str) and family in PROFILES, "no CFW runner profile for this family")
    repository, profile, version_pattern = PROFILES[family]
    version = target["version"]
    require(matches(version_pattern, version) and matches(WINE_VERSION, target["wineVersion"])
            and target["wineVersion"] == version.split("-", 1)[0],
            "runner version does not match the profile and underlying Wine version")
    require(matches(rf"ghcr\.io/pelagians/{repository}@sha256:{HEX64}", target["image"])
            and matches(rf"sha256:{HEX64}", target["configId"]), "runner needs an exact OCI manifest and config")
    require(target["platform"] == "linux/amd64"
            and target["windowsArchitectures"] == ["pe32", "amd64"]
            and target["prefixArchitecture"] == "win64"
            and target["loaderMode"] in ("split-unix", "new-wow64")
            and target["sessionContract"] == SESSION and target["profile"] == profile,
            "runner platform, loader, prefix, session or profile is not supported by this producer interface")
    candidate = target["candidateId"]
    source = target["sourceRevision"]
    if candidate is not None or family in ("wine-development", "soda", "soda-experimental"):
        require(matches(HEX64, candidate) and matches(r"[a-f0-9]{40}", source),
                "discovered runner requires an exact producer candidate and upstream revision")
    else:
        require(source is None, "an upstream source revision requires a matching candidate label")


def validate_image(target: dict, inspected: dict) -> None:
    config_id = inspected.get("Id", "").removeprefix("sha256:")
    labels = inspected.get("Config", {}).get("Labels") or {}
    require(inspected.get("Digest") == target["image"].split("@")[1]
            and config_id == target["configId"].removeprefix("sha256:")
            and f"{inspected.get('Os')}/{inspected.get('Architecture')}" == target["platform"]
            and labels.get("org.pelagian.cage.session-contract") == target["sessionContract"],
            "runner image does not match the declared OCI identity, platform and session")
    if target["candidateId"] is not None:
        require(labels.get("io.cage.runtime.candidate") == target["candidateId"]
                and labels.get("org.opencontainers.image.revision") == target["sourceRevision"],
                "runner image labels do not bind the declared candidate and upstream revision")


def one_line(command: list[str], *, stderr: bool = False) -> str:
    result = subprocess.run(command, capture_output=True, check=True, text=True, timeout=20)
    lines = (result.stderr if stderr else result.stdout).splitlines()
    require(len(lines) == 1 and bool(lines[0]), "runner did not return one executable version line")
    return lines[0]


def observe() -> dict:
    programs = {}
    for name in ("wine", "wineboot", "wineconsole", "winepath", "wineserver"):
        found = shutil.which(name)
        require(found is not None, f"runner executable is absent: {name}")
        path = Path(found).resolve(strict=True)
        programs[name] = {"path": str(path), "sha256": sha256(path)}
    root = Path(programs["wine"]["path"]).parent.parent / "lib/wine"
    modules = {}
    for name in ("x86_64-unix/ntdll.so", "i386-unix/ntdll.so",
                 "x86_64-windows/ntdll.dll", "i386-windows/ntdll.dll"):
        path = root / name
        if path.is_file():
            modules[name] = sha256(path)
    require({"x86_64-unix/ntdll.so", "x86_64-windows/ntdll.dll", "i386-windows/ntdll.dll"} <= modules.keys(),
            "runner does not expose both Windows architectures and its AMD64 Unix loader")
    machine = platform.machine()
    architecture = "amd64" if machine == "x86_64" else machine
    return {
        "platform": f"{platform.system().lower()}/{architecture}",
        "loaderMode": "split-unix" if "i386-unix/ntdll.so" in modules else "new-wow64",
        "wineVersion": one_line(["wine", "--version"]),
        "wineserverVersion": one_line(["wineserver", "--version"], stderr=True),
        "programs": programs,
        "loaderModules": modules,
    }


def validate_observation(target: dict, observed: dict) -> None:
    suffix = " (Staging)" if target["family"] == "wine-staging" else ""
    wine = f"wine-{target['wineVersion']}{suffix}"
    server = f"Wine {target['wineVersion']}"
    require(observed["platform"] == target["platform"] and observed["loaderMode"] == target["loaderMode"],
            f"runner platform or loader observation does not match the target: "
            f"{observed['platform']} {observed['loaderMode']}")
    # Staging adds its suffix through the Wine loader; wineserver versions can
    # omit it. The actual line and binary hashes are still bound to the image.
    require(observed["wineVersion"] == wine and observed["wineserverVersion"] in (server, server + suffix),
            f"runner executable versions do not match the target: "
            f"{observed['wineVersion']!r}, {observed['wineserverVersion']!r}; expected {wine!r}")
    # Distinguish the two Bottles releases even if both report wine-11.0.
    if target["family"] in ("soda", "soda-experimental"):
        tag_suffix = "-experimental" if target["family"] == "soda-experimental" else ""
        runner_path = f"/opt/soda-{target['version']}{tag_suffix}-x86_64/bin"
        require(all(Path(program["path"]).parent == Path(runner_path) for program in observed["programs"].values()),
                "Bottles executables do not resolve into the exact declared release")


def bind(target: dict, root: Path) -> dict:
    validate_target(target)
    inspection = json.loads(subprocess.check_output(
        ["podman", "image", "inspect", target["image"]], timeout=30))
    require(isinstance(inspection, list) and len(inspection) == 1, "ambiguous runner image inspection")
    validate_image(target, inspection[0])
    observed = json.loads(subprocess.check_output(
        ["podman", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
         "--image-volume", "ignore", "--userns", "keep-id", "--entrypoint", "/usr/bin/python3",
         "-v", f"{root / 'compat/runner_identity.py'}:/cfw-runner-identity.py:ro,z",
         target["configId"], "/cfw-runner-identity.py", "observe"], timeout=90))
    validate_observation(target, observed)
    revision = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True, timeout=10).strip()
    return {"schemaVersion": BINDING_SCHEMA, "target": target, "observed": observed, "cfwRevision": revision,
            "dependencyLockSha256": sha256(root / "compat/runtime-inputs.json")}


def prepare_contract(binding_path: Path, revision: str, image: str, expected_wine: str, root: Path) -> dict:
    binding = read_json(binding_path)
    require(matches(r"[a-f0-9]{40}", revision) and binding.get("cfwRevision") == revision
            and binding.get("schemaVersion") == BINDING_SCHEMA
            and binding.get("dependencyLockSha256") == sha256(root / "compat/runtime-inputs.json"),
            "runner binding, CFW revision or dependency lock does not match")
    target = binding["target"]
    validate_target(target)
    observed = observe()
    validate_observation(target, observed)
    require(binding["observed"] == observed and target["image"] == image
            and observed["wineVersion"] == expected_wine,
            "runner image, version or executable identities changed since OCI inspection")
    contract = read_json(root / "compat/contract.json")
    contract["schemaVersion"] = CONTRACT_SCHEMA
    contract["build"]["wineCandidates"] = [target["wineVersion"]]
    contract["build"]["expectedWineExecutableVersion"] = observed["wineVersion"]
    contract["build"]["runnerBindingSha256"] = sha256(binding_path)
    contract["artifact"]["runtimeCompatibility"] = "exact-runner-binding"
    return contract


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("observe")
    commands.add_parser("interface")
    bind_command = commands.add_parser("bind")
    bind_command.add_argument("target", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("binding", type=Path)
    verify.add_argument("revision")
    contract = commands.add_parser("contract")
    contract.add_argument("binding", type=Path)
    contract.add_argument("revision")
    contract.add_argument("image")
    contract.add_argument("wine_version")
    contract.add_argument("output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    if args.command == "interface":
        print(CONTRACT_SCHEMA)
    elif args.command == "observe":
        print(json.dumps(observe(), sort_keys=True))
    elif args.command == "bind":
        print(json.dumps(bind(read_json(args.target), root), indent=2, sort_keys=True))
    elif args.command == "contract":
        generated = prepare_contract(args.binding, args.revision, args.image, args.wine_version, root)
        with args.output.open("x", encoding="utf-8") as out:
            out.write(json.dumps(generated, indent=2, sort_keys=True) + "\n")
    else:
        binding = read_json(args.binding)
        require(matches(r"[a-f0-9]{40}", args.revision) and binding.get("cfwRevision") == args.revision
                and binding.get("schemaVersion") == BINDING_SCHEMA
                and binding.get("dependencyLockSha256") == sha256(root / "compat/runtime-inputs.json"),
                "runner binding, CFW revision or dependency lock does not match")
        validate_target(binding["target"])
        observed = observe()
        validate_observation(binding["target"], observed)
        require(binding["observed"] == observed, "runner executable identities changed since the OCI inspection")


if __name__ == "__main__":
    main()
