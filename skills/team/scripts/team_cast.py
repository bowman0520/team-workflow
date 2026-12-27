"""Standalone Codex and Antigravity adapter. No discovery fallback, model calls or writes at import."""
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

SKILLS = Path(__file__).resolve().parents[2]
SCENES = {"plan-gpt": "plan", "plan-neon": "plan", "plan-opus": "plan", "opinion": "ask",
          "advice": "ask", "review": "review", "work": "work"}


def git(folder, *args):
    result = subprocess.run(["git", "--no-optional-locks", "-C", str(folder), *args],
                            capture_output=True)
    if result.returncode:
        raise ValueError("Git 无法核实项目状态，请检查仓库和基线后再继续")
    return result.stdout


def head(folder):
    if not (folder / ".git").exists():
        return "directory"
    # New projects may not have their first commit yet.
    return git(folder, "rev-parse", "--revs-only", "HEAD").decode().strip() or "unborn"


def check_small_backend_limit(folder, base):
    """Count the whole worktree against the start commit, including staged and new files."""
    handoff = "请记录 changed 后交 GPT 实施"
    if not re.fullmatch(r"[0-9a-f]{40,64}", base) or head(folder) in ("directory", "unborn"):
        raise ValueError("无法核实小块后端基线，" + handoff)
    tracked: dict[bytes, int] = {}
    for flags in ((), ("--cached",)):
        raw = iter(git(folder, "diff", *flags, "--raw", "-z", base, "--").split(b"\0"))
        for header in raw:
            if not header:
                continue
            old, new, _, _, status = header[1:].split()
            if old in (b"120000", b"160000") or new in (b"120000", b"160000"):
                raise ValueError("小块后端含链接或特殊文件，" + handoff)
            next(raw)  # Path, or source and destination for a rename/copy.
            if status.startswith((b"R", b"C")):
                next(raw)
        rows = iter(git(folder, "diff", *flags, "--numstat", "-z", base, "--").split(b"\0"))
        for row in rows:
            if not row:
                continue
            added, deleted, name = row.split(b"\t", 2)
            if b"-" in (added, deleted):
                raise ValueError("小块后端含二进制改动，" + handoff)
            if not name:  # With -z a rename has two NUL-separated names.
                next(rows)
                name = next(rows)
            tracked[name] = max(tracked.get(name, 0), int(added) + int(deleted))
    files = set(tracked)
    lines = sum(tracked.values())
    for name in git(folder, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
        if not name:
            continue
        files.add(name)
        path = folder / os.fsdecode(name)
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError("小块后端含链接或特殊文件，" + handoff)
            with path.open("rb") as stream:
                for line in stream:
                    if b"\0" in line:
                        raise ValueError("小块后端含未跟踪二进制文件，" + handoff)
                    lines += 1
        except OSError as exc:
            raise ValueError("无法读取未跟踪文件，" + handoff) from exc
    if len(files) > 3 or lines > 50:
        raise ValueError(f"小块后端实际 {len(files)} 文件 / {lines} 行，上限 3 文件 / 50 行，{handoff}")


def changes(folder):
    if not (folder / ".git").exists():
        paths = []
        skip = {".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache"}
        def on_error(exc):
            raise exc
        for root, dirs, files in os.walk(folder, onerror=on_error):
            dirs[:] = sorted(set(dirs) - skip)
            for name in sorted(files + [d for d in dirs if (Path(root) / d).is_symlink()]):
                paths.append((b"??", str((Path(root) / name).relative_to(folder))))
        return paths
    entries = git(folder, "status", "--porcelain=v1", "-z", "--no-renames", "-uall")
    return [(row[:2], os.fsdecode(row[3:])) for row in entries.split(b"\0") if row]


def fingerprint(folder):
    """Commit + index + changed/untracked content (never traverse symlinks)."""
    digest = hashlib.sha256(head(folder).encode())
    if (folder / ".git").exists():
        digest.update(git(folder, "ls-files", "-s", "-z"))
    for flags, name in changes(folder):
        path = folder / name
        digest.update(flags + os.fsencode(name) + b"\0")
        try:
            info = path.lstat()
        except FileNotFoundError:
            digest.update(b"deleted")
            continue
        digest.update(str(info.st_mode).encode() + b"\0")
        if stat.S_ISLNK(info.st_mode):
            digest.update(os.fsencode(os.readlink(path)))
        elif stat.S_ISREG(info.st_mode):
            content = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    content.update(block)
            digest.update(content.digest())
        else:
            raise ValueError("含子模块或特殊文件，需单独核实：" + name)
    return digest.hexdigest()


def load_cast():
    # A fresh module per invocation. No changes to the upstream skill or its model defaults.
    spec = importlib.util.spec_from_file_location("team_agent_cast", SKILLS / "agent-cast/cast.py")
    if spec is None or spec.loader is None:
        raise ValueError("无法加载 agent-cast/cast.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def route(role):
    member, model, _, effort = role
    if member == "antigravity":
        model += "-" + effort
    return dict(member=member, model=model, effort=effort)


def preflight():
    cast = load_cast()
    try:
        config = cast.load()
        for name, kind in (("codex", "codex"), ("antigravity", "agy")):
            m = config["members"].get(name)
            if not m or m["kind"] != kind or not cast.newest(m["cmd"][0]):
                raise ValueError("请检查 agent-cast 成员与本机命令：" + name)
        for scene in set(SCENES.values()):
            if cast.scene_of(scene)["write"] != (scene == "work"):
                raise ValueError("agent-cast 场景权限不匹配：" + scene)
        return cast, config
    except cast.Fail as exc:
        raise ValueError(str(exc)) from exc


def work_folder(source, supplied):
    if not supplied:
        raise ValueError("委派实施需要 --workdir 指向独立干净副本")
    folder = Path(supplied).resolve(strict=True)
    if source == folder or source in folder.parents or folder in source.parents:
        raise ValueError("实施目录必须是项目外的独立副本")
    base = head(source)
    if base in ("directory", "unborn"):
        if head(folder) != base or fingerprint(folder) != fingerprint(source):
            raise ValueError("尚无提交，请提供基线内容相同的独立项目副本")
        for _, name in changes(folder):
            path = folder / name
            if path.is_symlink() or (path.exists() and path.samefile(source / name)):
                raise ValueError("独立副本不能使用链接引用原文件")
    elif head(folder) != base or changes(folder):
        raise ValueError("实施目录必须为项目外、与当前 HEAD 一致的独立干净 Git 副本")
    return folder


def invoke(job, body, review_prompt=None):
    cast, config = preflight()
    member, model, effort = job["member"], job["model"], job["effort"]
    folder = Path(job["folder"])
    scene = cast.scene_of(SCENES[job["step"]])
    if not cast.usable(config, member, scene):
        raise ValueError("上次能力测试未通过，请先核实 " + member)
    failed = cast.load_state()["failed"].get(member)
    if failed and time.time() - failed["at"] < cast.retry_cooldown_seconds():
        raise ValueError(member + " 正在冷却，勿重复派发")
    if job["step"] == "review":
        if not review_prompt or scene["write"] or scene["exec"]:
            raise ValueError("缺少只读审查任务书")
        prompt = review_prompt
    else:
        if job["step"] == "work":
            boundary = ("仅实施前端及其测试，禁止修改后端。" if job["role"] == "neon" else
                        "仅实施非前端部分，禁止编写或修改前端代码、页面、样式、交互、客户端请求和前端测试。")
            body = boundary + "跨范围问题只列出位置和原因，交主控重新分工。\n" + body
        prompt = cast.compose_prompt(scene, str(folder), body +
                                     "\n禁止继续委派、调用 /team、读取凭据或访问生产数据。")
    # Upstream discards agy's raw metadata and can accept text from a nonzero exit.
    # Inspect the actual transport response before it is reduced to answer/session.
    original = cast._run_subprocess
    observed = {}

    def checked(args, **kwargs):
        kwargs["env"].pop("ANTIGRAVITY_ROOT_CONVERSATION_ID", None)
        code, stdout = original(args, **kwargs)
        if code:
            raise ValueError(f"{member} 退出码 {code}，不接受部分结果")
        if member == "antigravity":
            raw = cast._extract_json_object(stdout)
            if not raw or raw.get("error") or str(raw.get("status", "")).lower() in (
                    "failed", "error", "cancelled", "canceled", "running", "incomplete", "timeout"):
                raise ValueError("反重力返回错误或未完成")
            actual = raw.get("executedModel") or raw.get("model_id") or raw.get("model")
            depth = raw.get("thought_level") or raw.get("effort")
            if actual and actual not in (model, model.rsplit("-", 1)[0]):
                raise ValueError("反重力实际模型不符")
            if depth and depth != effort:
                raise ValueError("反重力实际深度不符")
            if actual:
                observed["executedModel"] = actual
            if depth or actual == model:
                observed["observedEffort"] = effort
        observed["exitCode"] = code
        return code, stdout

    cast._run_subprocess = checked
    try:
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as log:
            response = cast.call(config, member, scene, str(folder), prompt, scene["write"],
                                 None, log, once={"model": model, "effort": effort})
        if response["problems"] or observed.get("exitCode") != 0:
            raise ValueError("agent-cast 检查未通过：" + "，".join(response["problems"]))
        session = response.get("session")
        if not session or not re.fullmatch(r"[\w.:-]{1,200}", session) or not response["answer"].strip():
            raise ValueError("缺少新会话 ID 或有效回答")
        if member == "codex":
            # cast.call_codex validates the CLI's actual model, sandbox and effort header.
            observed.update(executedModel=model, observedEffort=effort)
        cast.note_success(member)
        return dict(source="agent-cast", taskId=member + ":" + session,
                    role=job["role"], member=member, requestedModel=model, effort=effort,
                    text=response["answer"].strip(), **observed)
    except (cast.Fail, ValueError) as exc:
        cast.note_failure(member, "team 调用失败，检查本地会话和模型")
        if isinstance(exc, cast.Fail):
            raise ValueError(member + " 未得到完整结果，请检查登录、额度及版本") from exc
        raise
