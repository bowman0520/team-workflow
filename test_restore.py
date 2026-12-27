import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class Restore(unittest.TestCase):
    def test_clean_install_repeat_and_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            hooks = root / ".gemini/config/hooks.json"
            hooks.parent.mkdir(parents=True)
            hooks.write_text('{"other": {"enabled": true}}')
            args = [sys.executable, "restore.py", "--antigravity"]
            env = dict(os.environ, HOME=tmp)
            subprocess.run(args, env=env, check=True)
            self.assertFalse((root / ".agents").exists())
            for _ in range(2):
                subprocess.run(args + ["--apply"], env=env, check=True)
            self.assertTrue(json.loads(hooks.read_text())["other"]["enabled"])
            self.assertIn("team-model", json.loads(hooks.read_text()))
            self.assertEqual(len(list(hooks.parent.glob("hooks.before-team.*"))), 1)
            for path in (".codex/skills/team", ".gemini/config/skills/team"):
                self.assertEqual((root / path).resolve(), root / ".agents/skills/team")
            file = root / ".agents/skills/team/SKILL.md"
            file.write_text("local edits")
            self.assertNotEqual(subprocess.run(args + ["--apply"], env=env).returncode, 0)
            self.assertEqual(file.read_text(), "local edits")
