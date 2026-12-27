"""Repository policy and local installation tests. Never install into the real HOME."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import team

REPO = Path(__file__).resolve().parents[3]
NAMES = ("team", "leader", "neat-freak", "agent-cast")


def snapshot(root):
    result = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            value = os.readlink(path)
        elif path.is_file():
            value = path.read_bytes()
        else:
            value = None
        result[path.relative_to(root)] = (path.lstat().st_mode, value)
    return result


class Guard(unittest.TestCase):
    def test_portable_paths(self):
        for folder, dirs, files in os.walk(REPO):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", ".mypy_cache", ".venv")]
            for name in files:
                path = Path(folder) / name
                content = os.fsencode(os.readlink(path)) if path.is_symlink() else path.read_bytes()
                self.assertNotIn(b"/" + b"Users/", content, str(path))

    def test_models_and_plan_comparison(self):
        expected = {role[1] for role in team.ROLES.values()}
        for name in ("README.md", "skills/team/SKILL.md", "skills/team/references/playbook.md"):
            body = (REPO / name).read_text()
            with self.subTest(document=name):
                self.assertNotRegex(body, r"(?i)carbon")
                models = set(re.findall(r"\b(?:gpt|gemini|claude)-[a-z0-9.-]+\b", body))
                self.assertEqual(models, expected)
                self.assertRegex(body, r"审批.*必须.*聊天.*展示.*方案对比.*表")
                if name == "skills/team/references/playbook.md":
                    self.assertRegex(body, r"(?m)^\| 议题 \|.*\|\n\|(?:---\|)+$")
                if name != "README.md":
                    for phrase in ("相同点", "不同点", "采纳哪家", "错误说法", "风险或亮点"):
                        self.assertIn(phrase, body)
        self.assertEqual(team.SCHEMA, 2)

    def test_shell_syntax(self):
        subprocess.run(["bash", "-n", str(REPO / "install.sh")], check=True)

    def fixture(self, username):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / username
        self.repo = self.home / ".agents/repos/team-workflow"
        shutil.copytree(REPO, self.repo, symlinks=True,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", ".mypy_cache", ".venv"))
        self.hooks = self.home / ".gemini/config/hooks.json"
        self.skills = self.home / ".agents/skills"
        self.backups = self.home / ".agents/backups"

    def run_install(self, *args, fail=False):
        env = dict(HOME=str(self.home), PATH=os.environ["PATH"],
                   AGENT_CAST_CONFIG=str(self.home / "missing-config.json"))
        result = subprocess.run(["bash", str(self.repo / "install.sh"), *args],
                                env=env, cwd=self.home, capture_output=True, text=True)
        self.assertEqual(result.returncode != 0, fail, result.stdout + result.stderr)
        return result.stdout

    def test_install_and_restore(self):
        for username, linked in (("dev-lab", True), ("Other User.02", False)):
            with self.subTest(username=username):
                self.fixture(username)
                old = self.skills / "team"
                old.mkdir(parents=True)
                (old / "notes").write_text("keep me")
                (self.skills / "leader").symlink_to("../legacy/leader")
                (self.skills / "neat-freak").symlink_to("neat-freak")
                (self.skills / "agent-cast").symlink_to(self.repo / "skills/agent-cast")
                claude = self.home / ".claude/skills"
                claude.parent.mkdir()
                if linked:
                    claude.symlink_to("../.agents/skills")
                else:
                    claude.mkdir()
                self.hooks.parent.mkdir(parents=True)
                preserved = {"antigravity-lark-approval": {"enabled": True, "rules": [1, "保留"]}}
                self.hooks.write_text(json.dumps(dict(preserved, **{"team-model": {"old": True}})))
                self.hooks.chmod(0o640)
                before = snapshot(self.home)
                for flags in ((), ("--dry-run",)):
                    self.run_install(*flags)
                    self.assertEqual(before, snapshot(self.home))
                output = self.run_install("--apply", "--skip-tests")
                self.assertIn("doctor 未通过", output)
                if linked:
                    self.assertIn("跳过", output)
                    self.assertEqual(os.readlink(claude), "../.agents/skills")
                backup, = self.backups.iterdir()
                entries = json.loads((backup / "manifest.json").read_text())["entries"]
                saved = next(e for e in entries if e["path"] == str(old))
                self.assertEqual(saved["type"], "directory")
                self.assertEqual((backup / saved["backup"] / "notes").read_text(), "keep me")
                self.assertFalse(any(e["path"] == str(self.skills / "agent-cast") for e in entries))
                for name in NAMES:
                    dest = self.repo / "skills" / name
                    self.assertEqual((self.skills / name).resolve(strict=True), dest)
                    for root in (self.hooks.parent / "skills", self.home / ".codex/skills", claude):
                        self.assertEqual((root / name).resolve(strict=True), dest)
                        if root != claude or not linked:
                            self.assertEqual(os.readlink(root / name), os.path.relpath(self.skills / name, root))
                hooks = json.loads(self.hooks.read_text())
                rule, = hooks.pop("team-model")["PreToolUse"]
                self.assertEqual(hooks, preserved)
                self.assertEqual(rule["matcher"], "run_command")
                cmd = shlex.split(rule["hooks"][0]["command"])
                self.assertTrue(os.access(cmd[0], os.X_OK))
                self.assertEqual(cmd[1:], ["-I", "-B", str(self.skills / "team/scripts/agy_session.py")])
                installed = snapshot(self.home)
                self.run_install("--apply", "--skip-tests", "--skip-doctor")
                self.assertEqual(installed, snapshot(self.home))
                self.run_install("--rollback", str(backup))
                after = snapshot(self.home)
                self.assertEqual(before, {k:v for k,v in after.items() if self.backups not in
                                          (self.home / k, *(self.home / k).parents)})

    def test_migrate_absolute_tool_links_and_restore(self):
        self.fixture("absolute")
        self.skills.mkdir()
        shared = self.skills / "team"
        shared.symlink_to(self.repo / "skills/team")
        roots = (self.hooks.parent / "skills", self.home / ".codex/skills", self.home / ".claude/skills")
        for root in roots:
            root.mkdir(parents=True)
            (root / "team").symlink_to(shared)
        self.run_install("--apply", "--skip-tests", "--skip-doctor")
        backup, = self.backups.iterdir()
        entries = json.loads((backup / "manifest.json").read_text())["entries"]
        saved = {e["path"]: backup / e["backup"] for e in entries}
        self.assertNotIn(str(shared), saved)
        for root in roots:
            self.assertEqual(os.readlink(root / "team"), os.path.relpath(shared, root))
            self.assertEqual(os.readlink(saved[str(root / "team")]), str(shared))
        self.run_install("--rollback", str(backup))
        for root in roots:
            self.assertEqual(os.readlink(root / "team"), str(shared))

    def fixture_installer(self):
        spec = importlib.util.spec_from_file_location("fixture_install", self.repo / "skills/team/scripts/install.py")
        installer = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, HOME=str(self.home)):
            spec.loader.exec_module(installer)
        self.assertEqual(installer.HOME, self.home)
        return installer

    def test_rollback_interrupted_before_symlink_creation(self):
        self.fixture("interrupted-link")
        old = self.skills / "team"
        old.mkdir(parents=True)
        (old / "notes").write_text("keep")
        untouched = self.skills / "leader"
        untouched.symlink_to("../legacy/leader")
        installer = self.fixture_installer()
        with mock.patch("builtins.print"), mock.patch.object(Path, "symlink_to", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                installer.install(*installer.plan())
        self.assertFalse(os.path.lexists(old))
        backup, = self.backups.iterdir()
        entries = json.loads((backup / "manifest.json").read_text())["entries"]
        self.assertIsNone(next(e for e in entries if e["path"] == str(self.hooks))["originalHash"])
        self.run_install("--rollback", str(backup))
        self.assertEqual((old / "notes").read_text(), "keep")
        self.assertEqual(os.readlink(untouched), "../legacy/leader")
        self.assertFalse(self.hooks.exists())

    def test_rollback_interrupted_before_hook_replace(self):
        self.fixture("interrupted")
        old = self.skills / "team"
        old.mkdir(parents=True)
        (old / "notes").write_text("keep")
        self.hooks.parent.mkdir(parents=True)
        original = b'{"old": true}'
        self.hooks.write_bytes(original)
        before = snapshot(self.home)
        installer = self.fixture_installer()
        atomic = installer.atomic

        def interrupt(path, content):
            if path == self.hooks:
                raise InterruptedError
            atomic(path, content)

        with mock.patch("builtins.print"), mock.patch.object(installer, "atomic", interrupt):
            with self.assertRaises(InterruptedError):
                installer.install(*installer.plan())
        backup, = self.backups.iterdir()
        manifest = json.loads((backup / "manifest.json").read_text())
        self.assertIs(manifest["completed"], False)
        hook = next(e for e in manifest["entries"] if e["path"] == str(self.hooks))
        self.assertEqual(hook["originalHash"], hashlib.sha256(original).hexdigest())
        self.assertEqual((backup / hook["backup"]).read_bytes(), original)
        self.assertEqual(self.hooks.read_bytes(), original)
        self.assertTrue(old.is_symlink())
        self.hooks.write_bytes(b'{"later": true}')
        modified = snapshot(self.home)
        self.run_install("--rollback", str(backup), fail=True)
        self.assertEqual(modified, snapshot(self.home))
        self.hooks.write_bytes(original)
        self.run_install("--rollback", str(backup))
        self.assertEqual(before, {k:v for k,v in snapshot(self.home).items() if self.backups not in
                                  (self.home / k, *(self.home / k).parents)})

    def test_completed_install_protects_user_deletions(self):
        for name in ("team", "hooks.json"):
            with self.subTest(deleted=name):
                self.fixture("deleted")
                old = self.skills / "team"
                old.mkdir(parents=True)
                self.hooks.parent.mkdir(parents=True)
                self.hooks.write_text("{}")
                self.run_install("--apply", "--skip-tests", "--skip-doctor")
                backup, = self.backups.iterdir()
                manifest = json.loads((backup / "manifest.json").read_text())
                self.assertIs(manifest["completed"], True)
                deleted = old if name == "team" else self.hooks
                deleted.unlink()
                before = snapshot(self.home)
                self.run_install("--rollback", str(backup), fail=True)
                self.assertEqual(before, snapshot(self.home))

    def test_broken_hook_prevents_all_writes(self):
        self.fixture("broken")
        self.run_install("--apply", "--skip-tests", "--skip-doctor")
        matched = self.hooks.read_text().rstrip()[:-1]
        (self.skills / "team").unlink()
        for content in ("{", "[]", "", '{"a":1,"a":2}',
                        *(matched + ', "bad": ' + c + '}' for c in ("NaN", "Infinity", "-Infinity"))):
            self.hooks.write_text(content)
            before = snapshot(self.home)
            self.run_install("--apply", "--skip-tests", "--skip-doctor", fail=True)
            self.assertEqual(before, snapshot(self.home))

    def test_restore_absent_hooks_and_protect_later_edits(self):
        self.fixture("fresh")
        self.run_install("--apply", "--skip-tests", "--skip-doctor")
        backup, = self.backups.iterdir()
        original = self.hooks.read_bytes()
        self.hooks.write_text('{"other": 1}')
        before = snapshot(self.home)
        self.run_install("--rollback", str(backup), fail=True)
        self.assertEqual(before, snapshot(self.home))
        self.hooks.write_bytes(original)
        self.run_install("--rollback", str(backup))
        for path in (self.hooks, self.skills, self.home / ".codex", self.home / ".claude", self.home / ".gemini"):
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
