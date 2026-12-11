"""The nightly harness-images workflow must pass the CLI version to the build (#1133): the install is one RUN line with
the same text every night, so without a changing build argument the persistent builder's layer cache never sees a release."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".forgejo/workflows/harness-images.yml").read_text()


class HarnessImagesWorkflow(unittest.TestCase):
    def test_the_build_gets_the_resolved_version(self):
        build = re.search(r"docker buildx build .*?\.\n", WORKFLOW, re.S).group(0)
        self.assertIn('--build-arg "HARNESS_VERSION=$v"', build)
        self.assertIn("ARG HARNESS_VERSION", (ROOT / "deploy/harness.Dockerfile").read_text())

    def test_every_harness_has_a_package_to_look_up(self):
        for h in ("claude", "codex", "opencode", "copilot"):
            self.assertRegex(WORKFLOW, rf"\n\s+{h}\)\s+pkg=\S+ ;;")

    def test_the_version_is_checked_before_it_is_used(self):
        line = re.search(r"\[\[ \$v =~ .*?\]\] \|\| \{.*?\}", WORKFLOW).group(0)
        # the lookup comes before the check, and the check before the build
        self.assertLess(WORKFLOW.index("registry.npmjs.org"), WORKFLOW.index(line))
        self.assertLess(WORKFLOW.index(line), WORKFLOW.index("docker buildx build"))

        def accepts(v):
            return subprocess.run(["bash", "-c", f'v="$1"; {line}', "x", v], capture_output=True).returncode == 0
        for good in ("2.1.341", "0.9.0-beta.1", "1.0.0+build5"):
            self.assertTrue(accepts(good), good)
        for bad in ("", "null", "1.0\nHARNESS=x", "1.0 --build-arg X=y", "$(id)", "latest"):
            self.assertFalse(accepts(bad), repr(bad))

    def test_the_job_image_has_what_the_lookup_needs(self):
        self.assertRegex(WORKFLOW, r"apk add -q [^\n]*\bcurl\b[^\n]*\bjq\b")


if __name__ == "__main__":
    unittest.main()
