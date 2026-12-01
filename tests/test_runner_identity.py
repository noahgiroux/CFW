import importlib.util
from pathlib import Path
import unittest


SPEC = importlib.util.spec_from_file_location(
    "runner_identity", Path(__file__).resolve().parents[1] / "compat/runner_identity.py"
)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def soda_target(family="soda"):
    return {
        "schemaVersion": runner.TARGET_SCHEMA,
        "family": family,
        "version": "11.0-10",
        "wineVersion": "11.0",
        "sourceRevision": "a" * 40,
        "candidateId": "b" * 64,
        "image": "ghcr.io/pelagians/cage-wine@sha256:" + "c" * 64,
        "configId": "sha256:" + "d" * 64,
        "platform": "linux/amd64",
        "windowsArchitectures": ["pe32", "amd64"],
        "prefixArchitecture": "win64",
        "loaderMode": "split-unix",
        "sessionContract": runner.SESSION,
        "profile": "bottles",
    }


class RunnerIdentityTests(unittest.TestCase):
    def test_observed_version_does_not_authorize_another_bottles_release(self):
        target = soda_target()
        runner.validate_target(target)
        observed = {"platform": "linux/amd64", "loaderMode": "split-unix",
                    "wineVersion": "wine-11.0", "wineserverVersion": "Wine 11.0",
                    "programs": {"wine": {"path": "/opt/soda-11.0-10-x86_64/bin/wine"}}}
        runner.validate_observation(target, observed)
        with self.assertRaisesRegex(ValueError, "exact declared release"):
            runner.validate_observation(soda_target("soda-experimental"), observed)
        with self.assertRaisesRegex(ValueError, "loader observation"):
            runner.validate_observation(target, {**observed, "loaderMode": "new-wow64"})

    def test_staging_version_is_exact_even_when_the_server_does_not_add_the_suffix(self):
        target = {**soda_target(), "family": "wine-staging", "version": "11.10", "wineVersion": "11.10",
                  "profile": "winehq-staging", "candidateId": None, "sourceRevision": None,
                  "image": "ghcr.io/pelagians/cage-wine-staging@sha256:" + "c" * 64}
        observed = {"platform": "linux/amd64", "loaderMode": "split-unix",
                    "wineVersion": "wine-11.10 (Staging)", "wineserverVersion": "Wine 11.10"}
        runner.validate_target(target)
        runner.validate_observation(target, observed)
        with self.assertRaisesRegex(ValueError, "executable versions"):
            runner.validate_observation(target, {**observed, "wineVersion": "wine-11.10"})

    def test_candidate_must_bind_platform_config_and_upstream_revision(self):
        target = soda_target()
        image = {
            "Id": "d" * 64,
            "Digest": target["image"].split("@")[1],
            "Os": "linux",
            "Architecture": "amd64",
            "Config": {"Labels": {
                "org.pelagian.cage.session-contract": runner.SESSION,
                "io.cage.runtime.candidate": target["candidateId"],
                "org.opencontainers.image.revision": target["sourceRevision"],
            }},
        }
        runner.validate_image(target, image)
        with self.assertRaisesRegex(ValueError, "OCI identity"):
            runner.validate_image(target, {**image, "Id": "e" * 64})
        with self.assertRaisesRegex(ValueError, "source revision|upstream revision"):
            runner.validate_image({**target, "sourceRevision": "f" * 40}, image)
        with self.assertRaisesRegex(ValueError, "exact producer candidate"):
            runner.validate_target({**target, "candidateId": None})
        with self.assertRaisesRegex(ValueError, "underlying Wine version"):
            runner.validate_target({**target, "wineVersion": "11.23"})
        with self.assertRaisesRegex(ValueError, "exact OCI manifest"):
            runner.validate_target({**target, "image": "ghcr.io/another/cage-wine@sha256:" + "c" * 64})
