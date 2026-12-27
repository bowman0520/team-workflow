"""Exercise checkpoints across processes without touching real tasks or models."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid

SCRIPT = str(Path(__file__).resolve().with_name("team.py"))
FIXTURES = {
    "gpt": ("codex", "gpt-6.3-astra", "reasoningEffort", "high"),
    "deep": ("codex", "gpt-6.3-astra", "reasoningEffort", "xhigh"),
    "sol": ("codex", "gpt-6.2-sol", "reasoningEffort", "high"),
    "neon": ("antigravity", "gemini-4-neon", "thought_level", "high"),
    "polish": ("antigravity", "gemini-4-neon", "thought_level", "medium"),
    "opus": ("antigravity", "claude-opus-5-5", "thought_level", "high"),
}


def fixture_repo(folder, env):
    """Import a fixed local Git fixture in a fresh temporary directory only."""
    def git(*args, payload=None):
        return subprocess.run(["git", *args], input=payload, env=env, cwd=folder,
                              check=True, capture_output=True).stdout
    git("init", "-q")
    ref = git("symbolic-ref", "HEAD").strip()
    git("fast-import", "--quiet", payload=b"commit " + ref + b"\n"
        b"committer Fixture <fixture@example.invalid> 1700000000 +0000\n"
        b"data 4\nbase\nM 100644 inline index.txt\ndata 7\ninitial\n\ndone\n")
    git("read-tree", "--reset", "-u", "HEAD")


def fake_receipt(actor, step="x"):
    p, name, key, level = FIXTURES[actor]
    return json.dumps(dict(status="completed", model=name, taskId=str(uuid.uuid4()),
                           summary="fixture " + step, providerInstanceId=p,
                           executedModel=name if p == "codex" else name + "-" + level,
                           options=[dict(id=key, value=level)]))


def assessment(*items, receipt=None):
    report = dict(verification="核对调用方与验收测试结果", findings=[
        dict(id=i, level=level, action=action, reason=reason)
        for i, level, action, reason in items])
    if receipt is not None:
        report["receipt"] = json.loads(receipt)
    return json.dumps(report, ensure_ascii=False)


class TeamRun(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name)
        # Only supply fixture identities. Never inherit Antigravity, T3, Codex,
        # AGENT_CAST_ACTIVE or a parent repository's Git environment.
        self.env = dict(HOME=str(self.home), PATH="/usr/bin:/bin:/usr/sbin:/sbin",
                        GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1",
                        T3CODE_THREAD_ID="main", CODEX_THREAD_ID="native")
        db = self.home / ".t3/userdata/statev2.sqlite"
        db.parent.mkdir(parents=True)
        self.runs = sqlite3.connect(db)
        self.addCleanup(self.runs.close)
        self.runs.execute("""CREATE TABLE orchestration_v2_projection_runs
                             (thread_id TEXT, status TEXT, payload_json TEXT)""")
        self.run_model("gpt-6.3-astra")
        self.ident = self.call("new", text="测试请求")["id"]

    def run_model(self, model, thread="main", status="running", effort="high", provider=None):
        provider = provider or ("antigravity" if str(model).startswith("gemini-") else "codex")
        key = "thought_level" if provider == "antigravity" else "reasoningEffort"
        selection = dict(instanceId=provider, model=model, options=[dict(id=key, value=effort)])
        with self.runs:
            self.runs.execute("INSERT INTO orchestration_v2_projection_runs VALUES (?, ?, ?)",
                              (thread, status, json.dumps(dict(modelSelection=selection))))

    def call(self, *args, text="", blocked=False, cwd=None):
        p = subprocess.run([sys.executable, SCRIPT, *args],
                           env=self.env,
                           input=text, text=True, capture_output=True,
                           cwd=cwd or getattr(self, "project", self.home))
        if blocked:
            self.assertNotEqual(p.returncode, 0, p.stdout)
            return p.stderr
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def add(self, step, *flags, actor=None, text=None, **kw):
        if actor:
            text = fake_receipt(actor, step)
        return self.call("add", self.ident, step, *flags, text=text or step, **kw)

    def facts(self, tier):
        return self.add("facts", "--tier", tier)

    def choose(self, mode, reply="u1", **kw):
        return self.add("opus-choice", "--choice", mode, "--reply", reply, text=mode, **kw)

    def build(self, actor="gpt", rev="build-A", **kw):
        if actor == "self":
            return self.add("built", "--self", "--revision", rev, **kw)
        return self.add("built", "--revision", rev, actor=actor, **kw)

    def review(self, verdict, actor="sol", rev="build-A", **kw):
        if not kw.get("blocked"):
            extra = ["--deep"] if actor == "deep" else []
            self.call("review-brief", self.ident, "--revision", rev, *extra, text="范围与验收")
        findings = [("1", "中", "退回", "重启后队列丢失")] if verdict == "reject" else []
        return self.add("review-" + verdict, "--revision", rev,
                        text=assessment(*findings, receipt=fake_receipt(actor)), **kw)

    def accept(self, step="pass", rev="build-A", **kw):
        return self.add(step, "--revision", rev, "--evidence", "5/5 tests", **kw)

    def neon_window(self):
        self.run_model("gemini-4-neon", "neon")
        self.env["T3CODE_THREAD_ID"] = "neon"
        s = self.call("new", text="/team full test")
        self.ident = s["id"]
        self.assertEqual((s["lead"], s["ownPlan"], s["peerPlan"]), ("neon", "plan-neon", "plan-gpt"))

    def test_frontend_requires_neon_including_rework(self):
        self.facts("small")
        self.add("approval")
        self.assertIn("--scope", self.add("start", blocked=True))
        for rev in ("first","fix"):
            s = self.add("start", "--scope", "frontend")["implementation"]
            self.assertEqual(s["target"]["model"], "gemini-4-neon")
            self.assertEqual(s["target"]["options"], {"thought_level":"high"})
            self.assertFalse(s["selfAllowed"])
            for actor in ("gpt","self","polish","deep"):
                self.build(actor, rev=rev, blocked=True)
            self.build("neon", rev=rev)
            self.accept("reject" if rev == "first" else "pass", rev=rev)

    def test_neon_writes_frontend_in_mixed_task(self):
        self.run_model("gemini-4-neon", "neon")
        self.env["T3CODE_THREAD_ID"] = "neon"
        self.ident = self.call("new", text="full stack")["id"]
        self.facts("medium")
        self.add("approval")
        s = self.add("start", "--scope", "mixed")
        self.assertEqual(s["implementation"]["role"], "gpt")
        self.build("neon", blocked=True)
        self.add("backend-done", "--self", blocked=True)
        self.add("backend-done", actor="neon", blocked=True)
        s = self.add("backend-done", actor="gpt")
        self.assertTrue(s["implementation"]["selfAllowed"])
        self.assertEqual(s["implementation"]["role"], "neon")
        self.accept(blocked=True)
        self.build("gpt", blocked=True)
        self.build("self")
        self.review("pass")
        self.assertEqual(self.accept()["rounds"], 1)

    def test_neon_t3(self):
        self.neon_window()
        self.assert_question(self.facts("small"))
        self.add("plan-neon", blocked=True)
        self.assertEqual(self.choose("A")["next"], ["plan-neon"])
        self.add("plan-gpt", actor="gpt", blocked=True)
        self.assertEqual(self.add("plan-neon")["next"], ["plan-gpt"])
        self.add("plan-gpt", blocked=True)
        self.add("plan-gpt", actor="neon", blocked=True)
        self.add("plan-gpt", actor="gpt")
        self.add("decision")
        self.add("approval")
        self.add("start", "--scope", "backend")
        self.build("self", blocked=True)
        self.build("neon", blocked=True)
        self.build()
        self.accept(blocked=True)
        self.review("pass")
        self.assertEqual(self.accept()["state"], "accepted")
        self.env["T3CODE_THREAD_ID"] = "main"
        self.add("closeout", blocked=True)

    def test_neon_opus_failure_keeps_peer(self):
        self.neon_window()
        self.facts("large")
        self.choose("B")
        self.add("reserve-opus", "--consent", "u1", blocked=True)
        self.add("plan-neon")
        rid = self.add("reserve-opus", "--consent", "u1")["clientRequestId"]
        self.assert_question(self.add("opus-failed", "--request-id", rid))
        self.assert_question(self.add("plan-gpt", actor="gpt"))
        self.choose("B", "u1", blocked=True)
        self.assertEqual(self.choose("A", "u2")["next"], ["decision"])

    def test_disabled_leads(self):
        for model, provider in (("gemini-pro-orchestrator-neon", "antigravity"),
                                ("gemini-4-carbon", "antigravity"), ("gemini-4-neon", "codex"),
                                ("claude-opus-5-5", "antigravity"), ("gpt-6.3-astra", "antigravity")):
            thread = model + provider
            self.run_model(model, thread, provider=provider)
            self.env["T3CODE_THREAD_ID"] = thread
            self.call("new", text="/team x", blocked=True)

    def test_wrong_window_pauses_before_creating_task(self):
        self.run_model("gpt-6.3-astra", "other", "completed")
        self.run_model("gpt-6.2-sol", "other")
        self.env["T3CODE_THREAD_ID"] = "other"
        for args in [("check",), ("new",), ("new", "--full")]:
            error = self.call(*args, text="/team test", blocked=True)
            self.assertIn("GPT 6.2 Sol", error)
            self.assertIn("GPT 6.3 Astra", error)
            self.assertIn("已暂停", error)
        self.assertEqual([s["id"] for s in self.call("list")], [self.ident])

    def test_recheck_before_start_without_losing_approval(self):
        self.facts("small")
        self.add("approval")
        before = self.call("show", self.ident)
        self.run_model("gemini-4-neon", "wrong")
        self.env["T3CODE_THREAD_ID"] = "wrong"
        self.assertIn("gemini-4-neon", self.add("start", "--scope", "backend", blocked=True))
        self.assertEqual(self.call("show", self.ident), before)
        self.assertEqual(self.call("status", self.ident)["next"], ["start"])
        self.run_model("gpt-6.3-astra", "switched", effort="xhigh")
        self.env["T3CODE_THREAD_ID"] = "switched"
        self.assertEqual(self.add("start", "--scope", "backend")["rounds"], 1)

    def test_unconfirmed_run_never_uses_default_or_another_thread(self):
        self.run_model(None, "unknown")
        self.run_model("gpt-6.3-astra", "duplicate")
        self.run_model("gpt-6.3-astra", "duplicate")
        for thread in ("missing", "unknown", "duplicate"):
            self.env["T3CODE_THREAD_ID"] = thread
            error = self.call("new", text="/team test", blocked=True)
            self.assertIn("无法确认", error)
        self.assertEqual(len(self.call("list")), 1)

    def test_standalone_codex_only_when_no_t3_thread(self):
        db = self.home / ".codex/state_5.sqlite"
        db.parent.mkdir()
        conn = sqlite3.connect(db)
        self.addCleanup(conn.close)
        with conn:
            conn.execute("CREATE TABLE threads (id TEXT, model TEXT, archived INTEGER)")
            conn.execute("INSERT INTO threads VALUES ('native', 'gpt-6.3-astra', 0)")
        self.env["T3CODE_THREAD_ID"] = "missing"
        self.assertIn("无法确认", self.call("check", blocked=True))
        del self.env["T3CODE_THREAD_ID"]
        self.assertEqual(self.call("check")["model"], "gpt-6.3-astra")
        del self.env["CODEX_THREAD_ID"]
        self.assertIn("无法确认", self.call("check", blocked=True))

    def test_antigravity_identity_does_not_fall_back_to_codex(self):
        self.env.pop("T3CODE_THREAD_ID")
        session = str(uuid.uuid4())
        self.env.update(ANTIGRAVITY_CONVERSATION_ID=session, ANTIGRAVITY_AGENT="1",
                        ANTIGRAVITY_ROOT_CONVERSATION_ID=session)
        db = self.home / ".codex/state_5.sqlite"
        db.parent.mkdir()
        conn = sqlite3.connect(db)
        self.addCleanup(conn.close)
        with conn:
            conn.execute("CREATE TABLE threads (id TEXT, model TEXT, archived INTEGER)")
            conn.execute("INSERT INTO threads VALUES ('native', 'gpt-6.3-astra', 0)")
        self.assertIn("无法确认", self.call("check", blocked=True))

    def test_high_risk_forces_deep_and_blocks_both_sol_verdicts(self):
        self.assertIn("medium", self.add("facts", "--tier", "small", "--risk", "high", blocked=True))
        s = self.add("facts", "--tier", "medium", "--risk", "high")
        self.assertEqual(s["reviewer"], "deep (high-risk required)")
        self.add("approval")
        self.add("start", "--scope", "backend")
        self.build("self")
        brief = self.call("review-brief", self.ident, "--revision", "build-A", text="风险")
        self.assertEqual(brief["target"]["options"], {"reasoningEffort": "xhigh"})
        for verdict in ("pass", "reject"):
            self.assertIn("expected deep", self.review(verdict, blocked=True))
        self.review("pass", "deep")
        self.assertEqual(self.accept()["state"], "accepted")

    def test_high_risk_upgrade_and_full(self):
        self.assertEqual(self.facts("small")["risk"], "normal")
        self.add("upgrade", "--tier", "medium", "--risk", "high")
        self.assertIn("降级", self.add("upgrade", "--tier", "large", "--risk", "normal", blocked=True))
        self.assertEqual(self.add("upgrade", "--tier", "large")["risk"], "high")
        self.ident = self.call("new", "--full", text="test")["id"]
        self.assertEqual(self.add("facts", "--tier", "small", "--risk", "high")["tier"], "large")

    def test_same_tier_high_risk_full_and_legacy(self):
        self.run_model("gemini-4-neon", "neon")
        self.env["T3CODE_THREAD_ID"] = "neon"
        for tier, legacy in (("large", False), ("large", True), ("medium", True)):
            with self.subTest(tier=tier, legacy=legacy):
                self.ident = self.call("new", text="legacy" if legacy else "/team full test")["id"]
                self.assertEqual(self.facts(tier if legacy else "small")["tier"], tier)
                if tier == "large":
                    self.choose("A")
                    self.add("plan-neon")
                    self.add("plan-gpt", actor="gpt")
                    self.add("decision")
                if legacy:
                    self.add("approval")
                    path = self.home / ".local/state/team" / (self.ident + ".json")
                    data = json.loads(path.read_text())
                    self.assertEqual(data["schema"], 2)
                    for entry in [data, *data["events"]]:
                        entry.pop("risk", None)
                    path.write_text(json.dumps(data))
                flags = ("upgrade", "--tier", tier, "--risk", "high")
                s = self.add(*flags)
                self.assertEqual((s["tier"], s["risk"], s["reviewer"]),
                                 (tier, "high", "deep (high-risk required)"))
                if tier == "large":
                    self.add("plan-neon")
                    self.add("plan-gpt", actor="gpt")
                    self.add("decision")
                self.add(*flags, blocked=True)
                self.add("approval")
                self.assertIn("高风险", self.add("start", "--scope", "backend", "--small-backend", blocked=True))
                self.add("start", "--scope", "backend")
                self.build("gpt")
                brief = self.call("review-brief", self.ident, "--revision", "build-A", text="风险")
                self.assertEqual(brief["target"]["options"], {"reasoningEffort": "xhigh"})
                self.assertIn("expected deep", self.review("pass", blocked=True))
                self.review("pass", "deep")

    def test_schema_two_without_risk_or_small_backend(self):
        self.facts("medium")
        self.add("approval")
        self.add("start", "--scope", "backend")
        path = self.home / ".local/state/team" / (self.ident + ".json")
        data = json.loads(path.read_text())
        self.assertEqual(data["schema"], 2)
        for entry in [data, *data["events"]]:
            entry.pop("risk", None)
            entry.pop("smallBackend", None)
        path.write_text(json.dumps(data))
        self.assertIsNone(self.call("status", self.ident)["risk"])
        self.assertEqual(self.call("show", self.ident), data)
        self.build("self")
        self.review("pass")
        self.assertEqual(self.accept()["state"], "accepted")

    def neon_backend(self, risk="normal", repo=True):
        self.run_model("gemini-4-neon", "neon")
        self.env["T3CODE_THREAD_ID"] = "neon"
        self.project = self.home / "project"
        self.project.mkdir()
        if repo:
            fixture_repo(self.project, self.env)
        self.ident = self.call("new", text="backend")["id"]
        self.add("facts", "--tier", "medium", "--risk", risk)
        self.add("approval")

    def test_small_backend_requires_explicit_eligible_start(self):
        self.assertIn("仅用于", self.add("facts", "--small-backend", blocked=True))
        self.assertIn("仅用于", self.call("status", self.ident, "--risk", "high", blocked=True))
        self.facts("small")
        self.add("approval")
        flags = ("start", "--scope", "backend", "--small-backend")
        self.assertIn("仅 Neon", self.add(*flags, blocked=True))
        self.neon_backend(repo=False)
        self.assertIn("前端", self.add("start", "--scope", "frontend", "--small-backend", blocked=True))
        self.assertIn("基线提交", self.add(*flags, blocked=True))
        subprocess.run(["git", "init", "-q"], cwd=self.project, env=self.env, check=True)
        self.assertIn("基线提交", self.add(*flags, blocked=True))

    def test_high_risk_neon_cannot_self_build_backend(self):
        self.neon_backend("high")
        self.assertIn("高风险", self.add("start", "--scope", "mixed", "--small-backend", blocked=True))
        self.assertFalse(self.add("start", "--scope", "backend")["implementation"]["selfAllowed"])
        self.build("self", blocked=True)

    def test_small_backend_boundary_and_recovery(self):
        self.neon_backend()
        work = self.add("start", "--scope", "backend", "--small-backend")["implementation"]
        self.assertTrue(work["selfAllowed"])
        event = self.call("show", self.ident)["events"][-1]
        self.assertTrue(event["smallBackend"])
        self.assertRegex(event["base"], "^[a-f0-9]{40,64}$")
        (self.project / "index.txt").write_text("changed")
        subprocess.run(["git", "add", "index.txt"], cwd=self.project, env=self.env, check=True)
        (self.project / "new\tfile").write_text("a\n" * 47)
        extra = self.project / "new\nfile"
        extra.write_text("b\nc")
        self.assertIn("51 行", self.build("self", blocked=True))
        extra.write_text("b")
        self.build("self")
        self.review("pass")
        self.accept()

    def test_small_backend_counts_staged_lines_once_even_if_worktree_restored(self):
        self.neon_backend()
        self.add("start", "--scope", "backend", "--small-backend")
        path = self.project / "index.txt"
        original = path.read_bytes()
        path.write_bytes(b"x\n" * 80 + original)
        subprocess.run(["git", "add", path.name], cwd=self.project, env=self.env, check=True)
        path.write_bytes(original)
        self.assertIn("1 文件 / 80 行", self.build("self", blocked=True))
        path.write_bytes(b"x\n" * 30 + original)
        subprocess.run(["git", "add", path.name], cwd=self.project, env=self.env, check=True)
        self.build("self")

    def test_small_backend_combines_per_file_maxima(self):
        self.neon_backend()
        self.add("start", "--scope", "backend", "--small-backend")
        staged = self.project / "extra"
        staged.write_text("a\n" * 25)
        subprocess.run(["git", "add", staged.name], cwd=self.project, env=self.env, check=True)
        staged.unlink()
        path = self.project / "index.txt"
        path.write_bytes(b"x\n" * 26 + path.read_bytes())
        self.assertIn("2 文件 / 51 行", self.build("self", blocked=True))

    def test_small_backend_rejects_staged_special_files_and_binary(self):
        self.neon_backend()
        self.add("start", "--scope", "backend", "--small-backend")
        path = self.project / "extra"

        def git(*args):
            return subprocess.run(["git", *args], cwd=self.project, env=self.env, check=True,
                                  capture_output=True, text=True).stdout.strip()

        path.symlink_to("index.txt")
        git("add", path.name)
        self.assertIn("链接或特殊文件", self.build("self", blocked=True))
        path.unlink()
        self.assertIn("链接或特殊文件", self.build("self", blocked=True))
        git("update-index", "--cacheinfo", "160000", git("rev-parse", "HEAD"), path.name)
        self.assertIn("链接或特殊文件", self.build("self", blocked=True))
        git("rm", "--cached", "-f", path.name)
        path.write_bytes(b"x\0y")
        git("add", path.name)
        path.unlink()
        self.assertIn("二进制", self.build("self", blocked=True))

    def test_small_backend_counts_new_head_and_renames(self):
        self.neon_backend()
        self.add("start", "--scope", "backend", "--small-backend")
        # Import the next fixture revision; an empty working diff against HEAD must not pass.
        def git(*args, payload=None):
            return subprocess.run(["git", *args], cwd=self.project, env=self.env, input=payload,
                                  check=True, capture_output=True).stdout
        ref = git("symbolic-ref", "HEAD").strip()
        base = git("rev-parse", "HEAD").strip()
        git("fast-import", "--quiet", payload=b"commit " + ref + b"\n"
            b"committer Fixture <fixture@example.invalid> 1700000001 +0000\ndata 4\nnext\nfrom "
            + base + b"\nR index.txt renamed\nM 100644 inline extra\ndata 102\n" + b"x\n" * 51 + b"\n\ndone\n")
        git("read-tree", "--reset", "-u", "HEAD")
        self.assertEqual(git("status", "--porcelain"), b"")
        self.assertIn("2 文件 / 51 行", self.build("self", blocked=True))

    def test_small_backend_mixed_overflow_then_handoff(self):
        self.neon_backend()
        self.add("start", "--scope", "mixed", "--small-backend")
        for n in range(4):
            (self.project / str(n)).write_text("a")
        self.assertIn("4 文件", self.add("backend-done", "--self", blocked=True))
        (self.project / "3").write_text("x\n" * 50)
        self.assertIn("53 行", self.add("backend-done", "--self", blocked=True))
        self.assertEqual(self.add("changed")["next"], ["start"])
        self.add("start", "--scope", "mixed")
        self.add("backend-done", "--self", blocked=True)
        self.add("backend-done", actor="gpt")
        self.build("self")

    def test_small_backend_rejects_binary_and_links(self):
        self.neon_backend()
        self.add("start", "--scope", "backend", "--small-backend")
        path = self.project / "extra"
        path.symlink_to("missing")
        self.assertIn("链接", self.build("self", blocked=True))
        path.unlink()
        for file in (path, self.project / "index.txt"):
            file.write_bytes(b"x\0y")
            self.assertIn("二进制", self.build("self", blocked=True))
            file.unlink()

    def test_unavailable_database_fails_before_writing(self):
        with tempfile.TemporaryDirectory() as empty:
            self.env["HOME"] = empty
            self.assertIn("无法确认", self.call("new", text="/team test", blocked=True))
            self.assertFalse((Path(empty) / ".local/state/team").exists())
            self.assertFalse((Path(empty) / ".t3/userdata/statev2.sqlite").exists())

    def test_small_self_build_without_review(self):
        s = self.facts("small")
        self.assertEqual((s["reviewer"], s["next"]), (None, ["approval"]))
        self.add("start", "--scope", "backend", blocked=True)
        self.add("approval")
        self.add("start", "--scope", "backend")
        self.build("neon", blocked=True)
        self.build("self")
        self.assertEqual(self.call("status", self.ident)["next"], ["pass", "reject"])
        self.review("pass", blocked=True)
        s = self.accept()
        self.assertEqual((s["state"], s["opusReservations"]), ("accepted", 0))
        self.add("start", "--scope", "backend", blocked=True)
        self.assertEqual(self.call("show", self.ident)["events"][0]["text"], "测试请求")

    def test_medium_needs_separate_review(self):
        self.facts("medium")
        self.add("approval")
        self.add("start", "--scope", "backend")
        self.add("note")
        self.add("advice", "--purpose", "copy", actor="neon")
        self.add("advice", actor="neon", blocked=True)
        self.add("advice", "--purpose", "report", actor="gpt", blocked=True)
        self.assertEqual(self.call("list")[0]["next"], ["built"])
        self.add("start", "--scope", "backend", blocked=True)
        self.build()
        self.call("review-brief", self.ident, "--revision", "build-A", text="范围与验收")
        self.accept(blocked=True)                      # medium cannot skip code review
        self.review("pass", actor="neon", blocked=True)
        self.review("pass", actor="gpt", blocked=True)  # implementer level is not a reviewer
        self.review("pass", rev="build-B", blocked=True)
        self.review("pass")
        self.add("pass", "--revision", "build-A", blocked=True)  # needs evidence
        s = self.accept()
        self.assertEqual(s["state"], "accepted")

    def test_deep_review_and_receipt_reuse(self):
        self.facts("medium")
        self.add("approval")
        self.add("start", "--scope", "backend")
        built = fake_receipt("gpt")
        self.add("built", "--revision", "r1", text=built)
        self.call("review-brief", self.ident, "--revision", "r1", "--deep", text="敏感改动")
        self.add("review-pass", "--revision", "r1", text=assessment(receipt=built), blocked=True)
        self.review("reject", actor="deep", rev="r1")
        self.add("start", "--scope", "backend")
        self.add("built", "--revision", "r2", text=built, blocked=True)
        self.build("self", rev="r2")
        self.review("pass", rev="r2")
        self.accept(rev="r2")

    def test_shared_brief_and_followup(self):
        self.facts("medium")
        self.add("approval")
        self.add("start", "--scope", "backend")
        self.build()
        def brief(rev="build-A", **kw):
            return self.call("review-brief", self.ident, "--revision", rev, "--deep",
                             text="复核队列恢复", **kw)
        report = json.loads(fake_receipt("deep"))
        report["summary"] = "1. [高] queue.py:23 重复扣费\n2. [低] api.py:3 提示不清"
        payload = assessment(("1","高","退回","队列重试会重复扣费"),
                             ("2","低","建议","提示不影响操作"), receipt=json.dumps(report))
        def decide(data, **kw):
            return self.add("review-reject", "--revision", "build-A", text=data, **kw)
        self.assertIn("review-brief", decide(payload, blocked=True))
        brief("other", blocked=True)
        first = brief()
        self.assertEqual(first, brief())
        self.assertNotIn("由写这次改动的助手", first["task"])
        self.assertEqual(first["target"]["options"], {"reasoningEffort":"xhigh"})
        self.assertEqual(first["reviewMode"], "first")
        for key in ("调用方", "不报代码风格", "同一个原因", "测试只看", "低：", "只看不改"):
            self.assertIn(key, first["task"])
        self.assertIn("回执模型", decide(assessment(receipt=fake_receipt("sol")), blocked=True))
        self.assertIn("原编号", decide(assessment(receipt=json.dumps(report)), blocked=True))
        self.assertIn("原编号", decide(assessment(("2","低","建议","可读性"), receipt=json.dumps(report)), blocked=True))
        self.assertIn("高风险", decide(payload.replace("退回", "建议"), blocked=True))
        self.assertIn("低风险", decide(payload.replace("建议", "退回"), blocked=True))
        self.add("review-pass", "--revision", "build-A", text=payload, blocked=True)
        decide(payload)
        self.add("start", "--scope", "backend")
        self.build(rev="V2")
        second = brief("V2")
        self.assertEqual(second["reviewMode"], "recheck")
        self.assertNotEqual(first["clientRequestId"], second["clientRequestId"])
        for key in ("队列重试会重复扣费","提示不影响操作","轻量复核","不报低风险","原编号","高：","中："):
            self.assertIn(key, second["task"])
        self.assertNotIn("只审这次改动", second["task"])
        self.review("pass", actor="deep", rev="V2")
        self.accept(rev="V2")

    def test_lead_verifies_findings(self):
        self.facts("medium")
        self.add("approval")
        self.add("start", "--scope", "backend")
        self.build()
        self.call("review-brief", self.ident, "--revision", "build-A", text="核对测试")
        report = json.loads(fake_receipt("sol"))
        report["summary"] = "1. [高] 误判\n2. [中] 旧行为\n3. [低] 建议"
        payload = assessment(("1","高","误报","调用前已有鉴权测试覆盖"),
                             ("2","中","建议","兼容旧版约定，本期不变"),
                             ("3","低","建议","建议增强提示"), receipt=json.dumps(report))
        for bad in ("{}", payload.replace("核对调用方与验收测试结果",""), payload.replace("兼容旧版约定，本期不变","")):
            self.add("review-pass", "--revision", "build-A", text=bad, blocked=True)
        self.add("review-reject", "--revision", "build-A", text=payload, blocked=True)
        self.add("review-pass", "--revision", "build-A", text=payload)
        self.assertEqual(len(self.call("show", self.ident)["events"][-1]["findings"]), 3)
        self.accept()

    def test_round_limit_and_extend(self):
        self.facts("medium")
        self.add("approval")
        for i in range(2):
            self.assertEqual(self.add("start", "--scope", "backend")["rounds"], i + 1)
            self.build()
            s = self.review("reject")
        self.assertEqual((s["state"], s["next"]), ("needs-user", ["extend"]))
        self.add("start", "--scope", "backend", blocked=True)
        self.add("extend", blocked=True)               # needs consent
        s = self.add("extend", "--consent", "user-msg-9")
        self.assertEqual((s["next"], s["roundLimit"]), (["start"], 3))
        self.add("start", "--scope", "backend")
        self.build()
        self.review("pass")
        s = self.accept("reject")
        self.assertEqual(s["next"], ["extend"])
        self.add("extend", "--consent", "user-msg-9", blocked=True)

    def test_large_plans_in_order(self):
        self.facts("large")
        self.choose("A")
        self.add("plan-neon", actor="neon", blocked=True)  # own plan first
        self.add("decision", blocked=True)
        self.add("plan-gpt")
        self.add("reserve-opus", "--consent", "u2", blocked=True)
        self.add("plan-neon", actor="gpt", blocked=True)
        self.add("plan-neon", actor="neon")
        self.add("plan-neon", actor="neon", blocked=True)
        self.add("approval", blocked=True)
        self.add("decision")
        self.add("reserve-opus", "--consent", "u1", blocked=True)
        self.add("approval")
        self.add("start", "--scope", "backend")
        self.build()
        self.review("pass")
        self.accept()

    def assert_question(self, result):
        self.assertEqual(result["tier"], "large")
        self.assertEqual(result["state"], "needs-user")
        self.assertEqual(result["next"], ["opus-choice"])
        self.assertIn("Claude Opus 5.5", result["question"]["title"])
        a, b = result["question"]["options"]
        self.assertIn("Gemini 4 Neon", a)
        self.assertNotIn("Opus", a)
        self.assertIn("Opus 5.5", b)
        self.assertNotIn("target", result)

    def test_wait_for_explicit_answer_and_resume_once(self):
        self.assert_question(self.facts("large"))
        self.assertIn("Opus 5.5", self.add("plan-gpt", blocked=True))
        self.add("approval", blocked=True)
        self.add("reserve-opus", "--consent", "u1", blocked=True)
        self.add("opus-choice", "--choice", "B", blocked=True)
        self.add("opus-choice", "--reply", "u1", blocked=True)
        self.choose("C", blocked=True)
        self.assert_question(self.call("status", self.ident))
        self.assertEqual(self.choose("A")["next"], ["plan-gpt"])
        self.choose("B", "u2", blocked=True)
        self.assertNotIn("question", self.call("status", self.ident))

    def test_smaller_tasks_skip_question(self):
        for tier in ("small", "medium"):
            self.ident = self.call("new", text=tier)["id"]
            result = self.facts(tier)
            self.assertNotIn("question", result)
            self.assertEqual(result["next"], ["approval"])
            self.choose("B", blocked=True)

    def test_full_forces_large(self):
        self.ident = self.call("new", text="/team full test")["id"]
        self.assert_question(self.facts("small"))
        self.ident = self.call("new", "--full", text="test")["id"]
        self.assert_question(self.facts("medium"))

    def test_opus_needs_consent_every_time(self):
        self.facts("large")
        self.choose("B")
        self.add("reserve-opus", blocked=True)
        self.add("reserve-opus", "--consent", "u1", blocked=True)  # own plan first
        s = self.add("plan-gpt")
        self.assertEqual(s["next"], ["reserve-opus"])
        self.assertEqual(s["consentRef"], "u1")
        self.add("reserve-opus", "--consent", "other", blocked=True)
        self.add("plan-neon", actor="neon", blocked=True)
        r = self.add("reserve-opus", "--consent", "u1")
        rid = r["clientRequestId"]
        self.assertEqual(r["target"], dict(providerInstanceId="antigravity",
                         model="claude-opus-5-5", options={"thought_level": "high"}))
        self.add("reserve-opus", "--consent", "u2", blocked=True)  # one in flight
        self.add("plan-neon", actor="neon")
        self.assertEqual(self.call("status", self.ident)["next"], ["opus-failed", "plan-opus"])
        self.add("decision", blocked=True)
        self.add("opinion", "--request-id", rid, actor="opus", blocked=True)
        self.add("plan-opus", "--request-id", rid, actor="neon", blocked=True)
        self.add("plan-opus", "--request-id", rid, actor="opus")
        self.add("reserve-opus", "--consent", "extra", blocked=True)
        self.add("decision")
        self.add("reserve-opus", "--consent", "u1", blocked=True)  # consent reused
        rid = self.add("reserve-opus", "--consent", "u3")["clientRequestId"]
        self.assertEqual(self.call("status", self.ident)["next"], ["opinion", "opus-failed"])
        self.add("approval", blocked=True)
        self.add("opinion", "--request-id", rid, actor="opus")
        self.add("approval")

    def test_failed_plan_requires_fresh_choice_before_retry_or_fallback(self):
        self.facts("large")
        self.choose("B")
        self.add("plan-gpt")
        rid = self.add("reserve-opus", "--consent", "u1")["clientRequestId"]
        self.assert_question(self.add("opus-failed", "--request-id", rid))
        self.assert_question(self.add("plan-neon", actor="neon"))
        self.add("plan-neon", actor="neon", blocked=True)
        self.add("decision", blocked=True)
        self.choose("B", "u1", blocked=True)
        self.assertEqual(self.choose("B", "u2")["next"], ["reserve-opus"])
        retry = self.add("reserve-opus", "--consent", "u2")["clientRequestId"]
        self.assertNotEqual(retry, rid)
        self.add("opus-failed", "--request-id", retry)
        self.assertEqual(self.choose("A", "u3")["next"], ["decision"])

    def test_in_progress_plan_predating_question_is_not_restarted(self):
        self.facts("large")
        path = self.home / ".local/state/team" / (self.ident + ".json")
        old = json.loads(path.read_text())
        old["events"].append(dict(step="plan-gpt", text="existing plan"))
        path.write_text(json.dumps(old))
        self.assertEqual(self.call("status", self.ident)["next"], ["plan-neon"])
        self.assertEqual(self.add("plan-neon", actor="neon")["next"], ["decision"])

    def test_failed_opus_does_not_refill(self):
        self.facts("medium")
        rid = self.add("reserve-opus", "--consent", "u1")["clientRequestId"]
        old = dict(status="completed", taskId="previous-level", summary="fixture",
                   providerInstanceId="antigravity", model="claude-opus-5-5",
                   executedModel="claude-opus-5-5-medium", options={"thought_level": "medium"})
        self.add("opinion", "--request-id", rid, text=json.dumps(old), blocked=True)
        self.add("opus-failed", "--request-id", "wrong", blocked=True)
        self.add("opus-failed", "--request-id", rid)
        self.add("reserve-opus", "--consent", "u1", blocked=True)
        retry = self.add("reserve-opus", "--consent", "u2")
        self.assertNotEqual(retry["clientRequestId"], rid)
        self.assertEqual(self.call("status", self.ident)["opusReservations"], 2)

    def test_upgrade(self):
        self.facts("small")
        s = self.add("upgrade", "--tier", "medium")
        self.assertIsNotNone(s["reviewer"])
        self.add("upgrade", "--tier", "small", blocked=True)
        self.add("approval")
        s = self.add("upgrade", "--tier", "large")
        self.assert_question(s)
        self.add("start", "--scope", "backend", blocked=True)

    def test_targets(self):
        t = self.call("targets")
        self.assertNotIn("opus", t)
        self.assertEqual(t["sol"]["model"], "gpt-6.2-sol")
        self.assertEqual(t["deep"]["options"], {"reasoningEffort": "xhigh"})

    def test_simultaneous_opus_reservation(self):
        from concurrent.futures import ThreadPoolExecutor
        self.facts("medium")

        def attempt(i):
            return subprocess.run([sys.executable, SCRIPT, "add", self.ident, "reserve-opus",
                                   "--consent", "c%d" % i], input="why", text=True,
                                  cwd=self.home, capture_output=True,
                                  env=self.env)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, range(2)))
        self.assertEqual(sum(r.returncode == 0 for r in results), 1)
        self.assertEqual(self.call("status", self.ident)["opusReservations"], 1)

    def test_isolation_and_legacy(self):
        state = self.home / ".local/state/team"
        self.assertEqual(state.stat().st_mode & 0o777, 0o700)
        self.assertEqual((state / (self.ident + ".json")).stat().st_mode & 0o777, 0o600)
        self.add("facts", "--tier", "small", cwd=state, blocked=True)
        self.call("show", "../outside", blocked=True)
        self.call("add", self.ident, "facts", "--tier", "small", text="  ", blocked=True)
        legacy = "20200101-000000-deadbeef"
        (state / (legacy + ".json")).write_text(json.dumps(dict(
            id=legacy, cwd=str(self.home), tier=None, full=False, events=[])))
        self.assertEqual(self.call("status", legacy)["state"], "legacy-read-only")
        self.call("add", legacy, "facts", "--tier", "small", text="x", blocked=True)


if __name__ == "__main__":
    unittest.main()
