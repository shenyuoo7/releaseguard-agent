"""Smoke-test the same profile preparation entry point used by the Windows launcher."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


DESKTOP = Path(__file__).resolve().parent


class LauncherTest(unittest.TestCase):
    def test_prepare_isolated_profile(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / "审查 profile"
            result = subprocess.run(
                [sys.executable, str(DESKTOP / "launch.py"), "--prepare-only",
                 "--state-dir", str(state)],
                env=dict(os.environ, DSH_HOME=str(root / "other"),
                         DEEPSEEK_API_KEY="test-credential-with-no-access"),
                capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((root / "other").exists())
            overlay = (state / "releaseguard.patch.yml").read_text(encoding="utf-8")
            self.assertNotIn("test-credential-with-no-access", overlay)
            rows = {item["id"]: item for item in json.loads(overlay) if "id" in item}
            self.assertTrue(all(rows[name]["disabled"] for name in
                                ("preset-ptc", "preset-minimal", "preset-cordis",
                                 "terminal-controller", "tool-working-directory")))
            config = rows["preset-standard"]["config"]
            self.assertEqual(config["name"], "ReleaseGuard")
            self.assertEqual([item["id"] for item in config["plugins"]],
                             ["persona", "releaseguard-review"])
            self.assertEqual(config["plugins"][1]["name"], (DESKTOP / "plugin.cjs").as_uri())
            brand = next(row["insert"][0] for row in json.loads(overlay) if "insert" in row)
            self.assertEqual(Path(brand["config"]["workspace"]),
                             DESKTOP.parent / "sample_projects" / "fastapi_bad_project")


if __name__ == "__main__":
    unittest.main()
