"""Exercise the installed agent-cast with offline executables only."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
import test_team

FAKE = r'''
import json, os, sys, uuid, pathlib, time
args = sys.argv[1:]
home = pathlib.Path.home()
mode = os.getenv("SIMULATE")
session = str(uuid.uuid4())
assert os.getenv("AGENT_CAST_ACTIVE") == "1" and "CODEX_THREAD_ID" not in os.environ
assert not any(k in os.environ for k in ("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_AGENT",
                                           "ANTIGRAVITY_ROOT_CONVERSATION_ID"))
with (home / "calls").open("a") as f:
    f.write(json.dumps(args) + "\n")
if mode == "wait":
    time.sleep(1)
if mode == "mutate":
    pathlib.Path("extra.txt").write_text("unexpected")
if "-p" in args:
    task = args[args.index("-p")+1]
    if "fixture-ui" in task:
        assert "仅实施前端" in task and "gemini-4-neon-high" in args
        pathlib.Path("ui.css").write_text("body { color: blue; }")
    data = dict(response="fixture proposal", conversation_id=session)
    if mode != "no-model":
        data["model"] = args[args.index("--model")+1] if mode != "wrong" else "other"
    if mode == "missing":
        del data["conversation_id"]
    print(json.dumps(data))
else:
    task = sys.stdin.read()
    assert "不再转交" in task
    (home/"last-prompt").write_text(task)
    if "do-work" in task:
        pathlib.Path("new.txt").write_text("change")
    pathlib.Path(args[args.index("-o")+1]).write_text(os.getenv("REPORT", "没有发现问题"))
    print("session id:", session, file=sys.stderr)
    for field, label in (("model", "model"), ("sandbox_mode", "sandbox"),
                         ("model_reasoning_effort", "reasoning effort")):
        item = next(a for a in args if a.startswith(field+"="))
        value = json.loads(item.split("=", 1)[1])
        print(label + ":", "other" if mode == "wrong" else value, file=sys.stderr)
if mode == "partial":
    sys.exit(2)
'''


class Standalone(unittest.TestCase):
    call = test_team.TeamRun.call
    add = test_team.TeamRun.add
    choose = test_team.TeamRun.choose
    build = test_team.TeamRun.build
    accept = test_team.TeamRun.accept
    facts = test_team.TeamRun.facts

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = root / "project"  # cwd for shared helpers
        self.home.mkdir()
        self.root = root
        self.env = dict(HOME=str(root), PATH="/usr/bin:/bin:/usr/sbin:/sbin",
                        CODEX_THREAD_ID="standalone", PYTHONDONTWRITEBYTECODE="1",
                        AGENT_CAST_CONFIG=str(root / "config.json"), GIT_CONFIG_NOSYSTEM="1")
        test_team.fixture_repo(self.home, self.env)
        (root / ".codex").mkdir()
        with sqlite3.connect(root / ".codex/state_5.sqlite") as db:
            db.execute("CREATE TABLE threads(id TEXT, model TEXT, archived INTEGER)")
            db.execute("INSERT INTO threads VALUES ('standalone','gpt-6.3-astra',0)")
        db.close()
        fake = root / "fixture"
        fake.write_text("#!" + sys.executable + "\n" + FAKE)
        fake.chmod(0o700)
        members = {name: dict(kind=kind, cmd=[str(fake)]) for name, kind in
                   (("codex","codex"), ("antigravity","agy"))}
        (root / "config.json").write_text(json.dumps(dict(members=members, scenes={}, tested={})))
        self.ident = self.call("new", text="/team test")["id"]

    def git(self, *args):
        subprocess.run(["git", *args], env=self.env, cwd=self.home, check=True, capture_output=True)

    def cast(self, step, *flags, **kwargs):
        return self.call("cast", self.ident, step, *flags, text=kwargs.pop("text", "fixture"), **kwargs)

    def status(self):
        return self.call("status", self.ident)

    def start(self):
        self.facts("medium")
        self.add("approval")
        self.add("start", "--scope", "backend")
        (self.home/"index.txt").write_text("modified")
        self.build("self")

    def observe(self, model="gemini-4-neon-high", cmd="python3 ~/.agents/skills/team/scripts/team.py check", root=None):
        session = self.env["ANTIGRAVITY_CONVERSATION_ID"]
        event = dict(hookEventName="PreToolUse", modelName=model, conversationId=session,
                     rootConversationId=root or session, lastUserInput="SHOULD_NOT_BE_SAVED",
                     toolCall=dict(name="run_command", args=dict(CommandLine=cmd)))
        script = Path(test_team.SCRIPT).with_name("agy_session.py")
        result = subprocess.run([sys.executable, str(script)], input=json.dumps(event),
                                env=self.env, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), {})

    def use_agy(self):
        session = str(uuid.uuid4())
        self.env.pop("CODEX_THREAD_ID")
        self.env.update(ANTIGRAVITY_CONVERSATION_ID=session, ANTIGRAVITY_AGENT="1",
                        ANTIGRAVITY_ROOT_CONVERSATION_ID=session)

    def test_codex_delegates_frontend_only_to_neon(self):
        self.facts("small")
        self.add("approval")
        self.add("start", "--scope", "frontend")
        self.build("self", blocked=True)
        copy = self.root / "frontend"
        self.git("clone", "--no-local", ".", str(copy))
        result = self.cast("work", "--workdir", str(copy), text="fixture-ui")["receipt"]
        self.assertEqual(result["executedModel"], "gemini-4-neon-high")
        self.assertFalse((self.home/"ui.css").exists())
        (self.home/"ui.css").write_bytes((copy/"ui.css").read_bytes())
        self.add("built", "--revision", "v1", "--result", result["taskId"])
        self.accept(rev="v1")

    def test_mixed_work_cannot_skip_or_swap_receipts(self):
        self.facts("medium")
        self.add("approval")
        self.add("start", "--scope", "mixed")
        for part, model in (("backend","gpt-6.3-astra"), ("frontend","gemini-4-neon-high")):
            copy = self.root / part
            self.git("clone", "--no-local", ".", str(copy))
            self.cast("work", "--workdir", str(copy), blocked=True)
            wrong = "backend" if part == "frontend" else "frontend"
            self.cast("work", "--part", wrong, "--workdir", str(copy), blocked=True)
            result = self.cast("work", "--part", part, "--workdir", str(copy),
                               text="fixture-ui" if part == "frontend" else "do-work")["receipt"]
            self.assertEqual(result["executedModel"], model)
            if part == "backend":
                self.assertIn("禁止编写或修改前端", (self.root/"last-prompt").read_text())
                (self.home/"new.txt").write_bytes((copy/"new.txt").read_bytes())
                self.add("built", "--revision", "r", "--result", result["taskId"], blocked=True)
                self.add("backend-done", "--result", result["taskId"])
            else:
                (self.home/"ui.css").write_bytes((copy/"ui.css").read_bytes())
                s = self.add("built", "--revision", "r", "--result", result["taskId"])
                self.assertIn("review-pass", s["next"])
                self.assertEqual(s["rounds"], 1)
        self.assertEqual(len((self.root/"calls").read_text().splitlines()), 2)

    def test_standalone_neon_writes_own_frontend(self):
        self.use_agy()
        def run(*args, **kwargs):
            self.observe()
            return test_team.TeamRun.call(self, *args, **kwargs)
        self.call = run
        self.ident = self.call("new", text="frontend")["id"]
        self.facts("small")
        self.add("approval")
        self.add("start", "--scope", "frontend")
        self.build("self")
        self.accept()
        self.assertFalse((self.root/"calls").exists())

    def test_high_risk_review_always_xhigh(self):
        self.add("facts", "--tier", "medium", "--risk", "high")
        self.add("approval")
        self.add("start", "--scope", "backend")
        self.build("self")
        r = self.cast("review", "--revision", "build-A")["receipt"]
        self.assertEqual((r["role"], r["executedModel"], r["observedEffort"]),
                         ("deep", "gpt-6.3-astra", "xhigh"))
        path = self.root / ".local/state/team" / (self.ident + ".json")
        original = path.read_bytes()
        changed = json.loads(original)
        changed["result"]["role"] = "sol"
        path.write_text(json.dumps(changed))
        self.assertIn("回执角色不符", self.add("review-pass", "--result", r["taskId"],
                      "--revision", "build-A", text=test_team.assessment(), blocked=True))
        path.write_bytes(original)
        self.add("review-pass", "--result", r["taskId"], "--revision", "build-A",
                 text=test_team.assessment())
        self.accept()

    def test_neon_small_backend_mixed(self):
        self.use_agy()
        def run(*args, **kwargs):
            self.observe()
            return test_team.TeamRun.call(self, *args, **kwargs)
        self.call = run
        self.ident = self.call("new", text="mixed")["id"]
        self.facts("small")
        self.add("approval")
        self.add("start", "--scope", "mixed", "--small-backend")
        (self.home/"api").write_text("x\n" * 51)
        self.assertIn("51 行", self.add("backend-done", "--self", blocked=True))
        (self.home/"api").write_text("x\n" * 50)
        self.add("backend-done", "--self")
        (self.home/"ui").write_text("y\n" * 80)
        self.build("self")
        self.accept()
        self.assertFalse((self.root/"calls").exists())

    def test_neon_local_end_to_end(self):
        self.use_agy()
        def run(*args, **kwargs):
            self.observe(cmd="python3 -B ~/.agents/skills/team/scripts/team.py " + " ".join(args))
            return test_team.TeamRun.call(self, *args, **kwargs)
        self.call = run
        self.assertEqual(self.call("check")["lead"], "neon")
        self.ident = self.call("new", text="/team full test")["id"]
        self.facts("large")
        self.choose("B")
        self.cast("plan-neon", blocked=True)
        self.assertEqual(self.add("plan-neon")["next"], ["reserve-opus"])
        rid = self.add("reserve-opus", "--consent", "u1")["clientRequestId"]
        self.cast("plan-opus", "--request-id", rid)
        self.add("plan-gpt", actor="gpt", blocked=True)
        result = self.cast("plan-gpt")
        self.assertEqual(result["receipt"]["executedModel"], "gpt-6.3-astra")
        self.assertEqual(result["status"]["next"], ["decision"])
        self.add("decision")
        self.add("approval")
        self.add("start", "--scope", "backend")
        self.build("self", blocked=True)
        copy = self.root / "neon-copy"
        self.git("clone", "--no-local", ".", str(copy))
        result = self.cast("work", "--workdir", str(copy), text="do-work")["receipt"]
        self.assertEqual(result["executedModel"], "gpt-6.3-astra")
        (self.home/"new.txt").write_bytes((copy/"new.txt").read_bytes())
        self.add("built", "--revision", "R", "--result", result["taskId"])
        result = self.cast("review", "--revision", "R")["receipt"]
        self.assertEqual(result["executedModel"], "gpt-6.2-sol")
        self.add("review-pass", "--result", result["taskId"], "--revision", "R", text=test_team.assessment())
        self.assertEqual(self.accept(rev="R")["state"], "accepted")
        self.assertEqual(self.add("closeout")["closeout"], "done")
        self.assertEqual(len((self.root / "calls").read_text().splitlines()), 4)

    def test_uncommitted_project_implementation(self):
        self.home = self.root / "fresh"
        self.home.mkdir()
        self.ident = self.call("new", text="fresh")["id"]
        self.facts("small")
        self.add("approval")
        self.add("start", "--scope", "backend")
        copy = self.root / "copy"
        copy.mkdir()
        src = self.home / "source"
        src.write_text("hello")
        self.cast("work", "--workdir", str(copy), blocked=True)
        (copy / "source").write_bytes(src.read_bytes())
        r = self.cast("work", "--workdir", str(copy), text="do-work")
        self.assertEqual(r["receipt"]["role"], "gpt")
        self.assertFalse((self.home / "new.txt").exists())

    def test_agy_hook_scope_and_proof(self):
        self.use_agy()
        self.observe(cmd="git status")
        directory = self.root / ".local/state/team-agy"
        self.assertFalse(directory.exists())
        self.call("check", blocked=True)
        self.observe(model="Gemini Neon (High)")
        path = directory / (self.env["ANTIGRAVITY_CONVERSATION_ID"] + ".json")
        self.assertNotIn("SHOULD_NOT_BE_SAVED", path.read_text())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.call("check")["lead"], "neon")
        self.call("check", blocked=True)
        self.observe()
        path.write_text(json.dumps(dict(model="gemini-4-neon", at=time.time()-1000)))
        self.call("check", blocked=True)
        self.observe(root=str(uuid.uuid4()))
        self.call("check", blocked=True)
        self.observe()
        self.observe(model="gemini-pro-orchestrator-neon")
        self.call("check", blocked=True)
        self.observe()
        self.env["CODEX_THREAD_ID"] = "standalone"
        self.call("check", blocked=True)

    def test_full_flow_with_review(self):
        self.assertEqual(self.call("check")["backend"], "agent-cast")
        self.assertIn("leader", self.call("doctor")["skills"])
        self.facts("large")
        self.cast("plan-neon", blocked=True)
        self.choose("A")
        self.add("plan-gpt")
        self.cast("plan-opus", blocked=True)
        self.add("plan-neon", actor="neon", blocked=True)
        self.assertFalse((self.root / "calls").exists())
        result = self.cast("plan-neon")["receipt"]
        self.assertEqual(result["executedModel"], "gemini-4-neon-high")
        self.add("decision")
        reply = self.cast("advice", "--purpose", "brief")
        self.assertEqual(reply["receipt"]["executedModel"], "gemini-4-neon-medium")
        self.cast("work", blocked=True)
        self.add("approval")
        self.add("start", "--scope", "backend")
        self.cast("work", "--workdir", str(self.home), blocked=True)
        copy = self.root / "copy"
        self.git("clone", "--no-local", ".", str(copy))
        result = self.cast("work", "--workdir", str(copy), text="do-work")["receipt"]
        self.assertEqual(result["executedModel"], "gpt-6.3-astra")
        self.assertFalse((self.home/"new.txt").exists())
        (self.home/"new.txt").write_bytes((copy/"new.txt").read_bytes())
        self.build("self", blocked=True)
        self.add("built", "--result", result["taskId"], "--revision", "R1")
        self.cast("review", "--revision", "wrong", blocked=True)
        reply = self.cast("review", "--revision", "R1")["receipt"]
        self.assertEqual(reply["executedModel"], "gpt-6.2-sol")
        self.add("review-pass", "--revision", "R1", "--result", result["taskId"], text=test_team.assessment(), blocked=True)
        self.add("review-pass", "--revision", "R1", "--result", reply["taskId"], text=test_team.assessment())
        self.assertEqual(self.accept(rev="R1")["state"], "accepted")
        report = self.cast("advice", "--purpose", "report")
        self.assertEqual(report["status"]["closeout"], "neat-freak")
        r = subprocess.run([sys.executable, test_team.SCRIPT, "inventory", self.ident],
                           cwd=self.home, env=self.env, text=True, capture_output=True, check=True)
        self.assertIn("neat-freak inventory", r.stdout)
        self.assertEqual(self.add("closeout")["closeout"], "done")
        self.add("closeout", blocked=True)

    def test_opus_once(self):
        self.facts("large")
        self.choose("B")
        self.add("plan-gpt")
        rid = self.add("reserve-opus", "--consent", "u1")["clientRequestId"]
        self.cast("plan-opus", "--request-id", "other", blocked=True)
        receipt = self.cast("plan-opus", "--request-id", rid)["receipt"]
        self.assertEqual(receipt["executedModel"], "claude-opus-5-5-high")
        self.cast("plan-opus", "--request-id", rid, blocked=True)
        self.assertEqual(len((self.root/"calls").read_text().splitlines()), 1)
        self.assertEqual(self.cast("plan-neon")["status"]["next"], ["decision"])

    def test_failed_opus_no_resend(self):
        self.facts("large")
        self.choose("B")
        self.add("plan-gpt")
        rid = self.add("reserve-opus", "--consent", "u1")["clientRequestId"]
        self.env["SIMULATE"] = "partial"
        self.assertIn("退出码", self.cast("plan-opus", "--request-id", rid, blocked=True))
        self.assertEqual(self.status()["next"], ["opus-choice"])
        self.cast("plan-opus", "--request-id", rid, blocked=True)
        self.choose("B", "u1", blocked=True)
        self.choose("A", "u2")
        self.assertEqual(self.status()["next"], ["plan-neon"])

    def test_no_claim_about_unreported_model(self):
        self.facts("medium")
        self.env["SIMULATE"] = "no-model"
        receipt = self.cast("advice", "--purpose", "copy")["receipt"]
        self.assertNotIn("executedModel", receipt)
        self.assertEqual(receipt["requestedModel"], "gemini-4-neon-high")

    def test_wrong_main_no_dispatch(self):
        self.facts("medium")
        self.env["T3CODE_THREAD_ID"] = "missing"
        self.cast("advice", "--purpose", "brief", blocked=True)
        self.env.pop("T3CODE_THREAD_ID")
        self.env["AGENT_CAST_ACTIVE"] = "1"
        self.cast("advice", "--purpose", "brief", blocked=True)
        self.assertFalse((self.root/"calls").exists())

    def test_no_cross_backend(self):
        path = self.root/".local/state/team"/(self.ident + ".json")
        task = json.loads(path.read_text())
        del task["backend"]
        path.write_text(json.dumps(task))
        self.assertEqual(self.status()["backend"], "t3")
        self.assertIn("原运行环境", self.add("facts", "--tier", "small", blocked=True))

    def test_missing_session(self):
        self.facts("medium")
        self.env["SIMULATE"] = "missing"
        self.assertIn("会话 ID", self.cast("advice", "--purpose", "copy", blocked=True))

    def test_changed_while_reading(self):
        self.start()
        self.env["SIMULATE"] = "mutate"
        self.assertIn("只读", self.cast("review", "--revision", "build-A", blocked=True))
        self.assertTrue((self.home/"extra.txt").exists())
        self.assertNotIn("pendingResult", self.status())
        self.assertEqual(self.add("changed")["next"], ["start"])

    def test_wrong_model(self):
        self.start()
        self.env["SIMULATE"] = "wrong"
        self.assertIn("未通过", self.cast("review", "--revision", "build-A", blocked=True))
        self.assertIn("冷却", self.cast("review", "--revision", "build-A", blocked=True))
        self.assertNotIn("pendingResult", self.status())

    def test_recheck_only_after_completed_review(self):
        self.start()
        self.add("changed")
        self.add("start", "--scope", "backend")
        self.build("self", rev="V2")
        self.assertEqual(self.status()["reviewMode"], "first")
        self.call("review-brief", self.ident, "--revision", "V2", text="test", blocked=True)
        self.env["REPORT"] = "1. [中] queue.py:4 恢复失败"
        rid = self.cast("review", "--revision", "V2")["receipt"]["taskId"]
        first = (self.root/"last-prompt").read_text()
        self.assertIn("只审这次改动", first)
        self.assertIn("git diff", first)
        self.assertIn("原编号", self.add("review-pass", "--revision", "V2", "--result", rid,
                                       text=test_team.assessment(), blocked=True))
        self.assertEqual(self.status()["pendingResult"], rid)
        spec = test_team.assessment(("1","中","退回","重启后恢复失败"))
        self.add("review-reject", "--revision", "V2", "--result", rid, text=spec)
        self.add("extend", "--consent", "user-extra-round")
        self.add("start", "--scope", "backend")
        self.build("self", rev="V3")
        del self.env["REPORT"]
        rid2 = self.cast("review", "--revision", "V3", text="已补重启恢复测试")["receipt"]["taskId"]
        second = (self.root/"last-prompt").read_text()
        self.assertNotEqual(rid, rid2)
        for term in ("重启后恢复失败","轻量复核","已补重启恢复测试","不报低风险","只看不改"):
            self.assertIn(term, second)
        self.assertNotIn("只审这次改动", second)
        self.add("review-pass", "--revision", "V3", "--result", rid2, text=test_team.assessment())
        self.accept(rev="V3")
        self.assertEqual(len((self.root/"calls").read_text().splitlines()), 2)

    def test_change_after_review(self):
        self.start()
        r = self.cast("review", "--deep", "--revision", "build-A")["receipt"]
        self.assertEqual(r["observedEffort"], "xhigh")
        self.add("review-pass", "--revision", "build-A", "--result", r["taskId"], text=test_team.assessment())
        (self.home/"index.txt").write_text("modified".upper())
        self.assertIn("产物已改变", self.accept(blocked=True))
        (self.home/"index.txt").write_text("modified")
        (self.home/"new.txt").write_text("new")
        self.assertIn("产物已改变", self.accept(blocked=True))
        self.assertEqual(self.add("changed")["next"], ["start"])

    def test_incomplete_work_requires_new_round(self):
        self.facts("medium")
        self.add("approval")
        self.add("start", "--scope", "backend")
        copy = self.root / "copy"
        self.git("clone", "--no-local", ".", str(copy))
        self.cast("work", "--workdir", str(copy), text="do-work")
        self.assertEqual(self.add("changed", text="partial result")["next"], ["start"])
        self.assertTrue((copy / "new.txt").is_file())
        self.add("start", "--scope", "backend")
        self.cast("work", "--workdir", str(copy), blocked=True)
        self.build("self")

    def test_crash_with_opus_reservation(self):
        self.facts("large")
        self.choose("B")
        self.add("plan-gpt")
        rid = self.add("reserve-opus", "--consent", "u1")["clientRequestId"]
        path = self.root/".local/state/team"/(self.ident + ".json")
        task = json.loads(path.read_text())
        task["inFlight"] = dict(id="interrupted-job", role="opus", requestId=rid)
        path.write_text(json.dumps(task))
        self.cast("plan-opus", "--request-id", rid, blocked=True)
        self.call("interrupted", self.ident, "--request-id", "wrong", text="test", blocked=True)
        state = self.call("interrupted", self.ident, "--request-id", "interrupted-job", text="verified")
        self.assertEqual(state["next"], ["opus-choice"])
        self.cast("plan-opus", "--request-id", rid, blocked=True)
        self.assertFalse((self.root/"calls").exists())

    def test_new_project(self):
        self.home = self.root / "new"
        self.home.mkdir()
        self.ident = self.call("new", text="project")["id"]
        self.start()
        reply = self.cast("review", "--revision", "build-A")["receipt"]
        self.add("review-pass", "--revision", "build-A", "--result", reply["taskId"], text=test_team.assessment())
        self.assertEqual(self.accept()["state"], "accepted")
        self.git("init", "-q")
        self.ident = self.call("new", text="new project")["id"]
        self.start()
        self.assertIn("pendingResult", self.cast("review", "--revision", "build-A")["status"])

    def test_t3_native_only(self):
        (self.root/".t3/userdata").mkdir(parents=True)
        with sqlite3.connect(self.root/".t3/userdata/statev2.sqlite") as db:
            db.execute("CREATE TABLE orchestration_v2_projection_runs(thread_id, status, payload_json)")
            db.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('test','running',?)",
                       (json.dumps(dict(modelSelection=dict(model="gpt-6.3-astra"))),))
        db.close()
        self.env["T3CODE_THREAD_ID"] = "test"
        self.ident = self.call("new", text="T3")["id"]
        self.start()
        self.assertIn("T3", self.cast("review", "--revision", "build-A", blocked=True))
        test_team.TeamRun.review(self, "pass")
        (self.home/"new.txt").write_text("late")
        self.assertIn("产物已改变", self.accept(blocked=True))
        self.assertFalse((self.root/"calls").exists())

    def test_concurrent_no_resend(self):
        self.start()
        self.env["SIMULATE"]="wait"
        p = subprocess.Popen([sys.executable, test_team.SCRIPT, "cast", self.ident, "review",
                              "--revision", "build-A"], env=self.env, cwd=self.home,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True)
        try:
            p.stdin.write("review")
            p.stdin.close()
            for _ in range(100):
                if (self.root/"calls").exists():
                    break
                time.sleep(.01)
            self.assertIn("inFlight", self.status())
            self.assertIn("勿重复", self.cast("review", "--revision", "build-A", blocked=True))
            self.assertEqual(p.wait(timeout=5), 0, p.stderr.read())
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()
            p.stderr.close()
        self.assertIn("pendingResult", self.status())


if __name__ == "__main__":
    unittest.main()
