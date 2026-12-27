"""Plan, install or undo the four personal skill links and the local model hook."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[3]
SKILLS_SRC = REPO / "skills"
HOME = Path.home().resolve()
BACKUPS = HOME / ".agents/backups"
SHARED = HOME / ".agents/skills"
HOOKS = HOME / ".gemini/config/hooks.json"
CLAUDE = HOME / ".claude/skills"
SKILLS = ("team", "leader", "neat-freak", "agent-cast")
EXECUTABLES = (SKILLS_SRC / "agent-cast/cast.py", SKILLS_SRC / "neat-freak/scripts/audit-inventory.sh")
SCRIPTS = SKILLS_SRC / "team/scripts"


def links():
    for name in SKILLS:
        yield SHARED / name, str(SKILLS_SRC / name)
        for root in (HOOKS.parent / "skills", HOME / ".codex/skills", CLAUDE):
            yield root / name, os.path.relpath(SHARED / name, root)


def kind(path):
    if path.is_symlink():
        return "link"
    if path.is_dir():
        return "directory"
    if path.is_file():
        return "file"
    if path.exists():
        raise ValueError(f"请先检查特殊文件 {path}")
    return "absent"


def parents(path):
    while path != HOME:
        if HOME not in path.parents or kind(path) not in ("directory", "absent"):
            raise ValueError(f"父目录异常或为软链，停止以免误写 {path}")
        yield path
        path = path.parent


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def atomic(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def merge_hook():
    def invalid_constant(value):
        raise ValueError("hooks.json 含非法 JSON 常量")

    def unique_keys(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("hooks.json 含重复键，请先核对原文件")
        return obj

    if kind(HOOKS) == "directory":
        raise ValueError("hooks.json 必须是 JSON 文件")
    original = HOOKS.read_bytes() if kind(HOOKS) != "absent" else None
    config = json.loads(original, object_pairs_hook=unique_keys,
                        parse_constant=invalid_constant) if original is not None else {}
    if not isinstance(config, dict):
        raise ValueError("hooks.json 顶层必须是对象")
    python = ("/usr/bin/python3" if os.access("/usr/bin/python3", os.X_OK)
              else (shutil.which("python3") or sys.executable))
    command = shlex.join([python, "-I", "-B", str(SHARED / "team/scripts/agy_session.py")])
    hook = dict(enabled=True, PreToolUse=[dict(matcher="run_command", hooks=[
        dict(type="command", command=command, timeout=5)])])
    if config.get("team-model") == hook:
        return original, None
    config["team-model"] = hook
    return original, encode(config)


def plan():
    # Resolve no destination through a symlinked skills directory.
    for root in (BACKUPS, SHARED, HOOKS.parent / "skills", HOME / ".codex/skills", CLAUDE.parent):
        list(parents(root))
    if CLAUDE.is_symlink():
        print(f"跳过 {CLAUDE}，skills 本身是软链，不在其中套建入口")
    elif kind(CLAUDE) not in ("directory", "absent"):
        raise ValueError(f"请检查 {CLAUDE}")
    for path in [SKILLS_SRC / name / "SKILL.md" for name in SKILLS] + [*EXECUTABLES, SCRIPTS / "agy_session.py"]:
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"缺少源文件或源文件为链接 {path}")
    original, merged = merge_hook()
    entries: list[dict[str, object]] = []
    missing: set[Path] = set()

    def remember(path, **fields):
        missing.update(p for p in parents(path.parent) if not p.exists())
        entry = dict(path=str(path), type=kind(path), backup=f"original-{len(entries)}", **fields)
        if path.is_symlink():
            entry["target"] = os.readlink(path)
        entries.append(entry)

    for path, target in links():
        if path.parent == CLAUDE and CLAUDE.is_symlink():
            continue
        if path.is_symlink() and os.readlink(path) == target:
            continue
        if path == REPO or path in REPO.parents:
            raise ValueError(f"仓库位于待替换目录内 {path}")
        print(f"备份已有入口并链接 {path} -> {target}")
        remember(path, link=target)
    if merged is not None:
        print(f"备份并合并 {HOOKS} 的 team-model")
        remember(HOOKS, installedHash=hashlib.sha256(merged).hexdigest(),
                 originalHash=hashlib.sha256(original).hexdigest() if original is not None else None)
    modes = {}
    for path in EXECUTABLES:
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & 0o111 != 0o111:
            print(f"增加执行权限 {path}")
            modes[str(path)] = mode
    manifest = dict(home=str(HOME), repo=str(REPO), entries=entries, modes=modes, completed=False,
                    createdDirs=sorted(map(str, missing)))
    return manifest, original, merged


def install(manifest, original, merged):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = BACKUPS / ("team-workflow-" + stamp)
    backup.mkdir(parents=True, mode=0o700)
    atomic(backup / "manifest.json", encode(manifest))
    print(f"备份目录 {backup}", flush=True)
    for directory in manifest["createdDirs"]:
        Path(directory).mkdir(exist_ok=True)
    for entry in manifest["entries"]:
        path = Path(entry["path"])
        saved = backup / entry["backup"]
        if kind(path) != entry["type"] or (path.is_symlink() and os.readlink(path) != entry["target"]):
            raise ValueError(f"入口已变化，请先核对 {path}")
        if path == HOOKS:
            if original is not None:
                shutil.copy2(path, saved, follow_symlinks=False)
            if (path.read_bytes() if path.exists() else None) != original:
                raise ValueError("hooks.json 已变化，请先核对备份")
            atomic(path, merged)
        else:
            if entry["type"] != "absent":
                path.rename(saved)
            path.symlink_to(entry["link"])
    for path, mode in manifest["modes"].items():
        Path(path).chmod(mode | 0o111)
    manifest["completed"] = True
    atomic(backup / "manifest.json", encode(manifest))


def rollback(backup):
    backup = backup.resolve(strict=True)
    if backup.parent != BACKUPS or not backup.name.startswith("team-workflow-"):
        raise ValueError("请指定本机 team-workflow 备份目录")
    list(parents(backup))
    manifest = json.loads((backup / "manifest.json").read_bytes())
    if manifest["home"] != str(HOME) or manifest["repo"] != str(REPO):
        raise ValueError("备份与当前用户或仓库不匹配")
    valid = dict(links())
    allowed_dirs = {p for path in [*valid, HOOKS] for p in path.parents if HOME in p.parents}
    if any(Path(d) not in allowed_dirs for d in manifest["createdDirs"]):
        raise ValueError("备份中的目录超出安装范围")
    for d in manifest["createdDirs"]:
        list(parents(Path(d)))
    for path, mode in manifest["modes"].items():
        if Path(path) not in EXECUTABLES or kind(Path(path)) != "file" or not 0 <= mode <= 0o7777:
            raise ValueError("备份中的脚本或权限异常")
    restore = []
    completed = manifest.get("completed", False)
    # Check every destination before undoing any link. Leave subsequent user edits alone.
    for i, entry in enumerate(manifest["entries"]):
        path = Path(entry["path"])
        if (path not in valid and path != HOOKS) or entry["backup"] != f"original-{i}":
            raise ValueError("备份条目超出安装范围")
        list(parents(path.parent))
        saved = backup / entry["backup"]
        current = kind(path)
        saved_type = kind(saved)
        original = current == entry["type"] and (current != "link" or os.readlink(path) == entry["target"])
        if path == HOOKS:
            if not completed and original and current == "absent":
                continue
            digest = None
            if current == "file" or (not completed and original and current == "link"):
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if not completed and original and digest and digest == entry.get("originalHash"):
                continue  # The atomic replacement never happened.
            installed = current == "file" and digest == entry["installedHash"]
        else:
            if not completed and saved_type == "absent" and original:
                continue  # The original entry hasn't moved yet.
            installed = current == "link" and os.readlink(path) == valid[path]
            if not completed and current == "absent" and saved_type != "absent":
                installed = True  # Interrupted between rename and symlink creation.
        if not installed:
            raise ValueError(f"安装后已有删除或其他修改，请先保留并核对 {path}")
        if saved_type != entry["type"] or (saved_type == "link" and os.readlink(saved) != entry["target"]):
            raise ValueError(f"备份类型或软链目标不符 {saved}")
        restore.append((path, saved, entry["type"]))
    for path, saved, old_type in reversed(restore):
        if old_type == "absent":
            path.unlink(missing_ok=True)
        else:
            if old_type == "directory":
                path.unlink(missing_ok=True)  # only an installed symlink can be here
            saved.replace(path)
    for path, mode in manifest["modes"].items():
        Path(path).chmod(mode)
    for d in reversed(manifest["createdDirs"]):
        path = Path(d)
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    print("已还原安装前状态，保留备份清单")


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--rollback", type=Path, metavar="BACKUP_DIR")
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--skip-doctor", action="store_true")
    args = parser.parse_args()
    if args.rollback:
        rollback(args.rollback)
        return
    manifest, original, merged = plan()
    if not manifest["entries"] and not manifest["modes"]:
        print("入口、权限和 hooks 已就绪，无需改动")
    elif args.apply:
        install(manifest, original, merged)
    if not args.apply:
        if not args.skip_tests:
            print("安装后运行离线单元测试")
        if not args.skip_doctor:
            print("安装后运行 team.py doctor")
        print("仅预览，未写入。使用 --apply 安装。")
        return
    print("已安装", flush=True)
    if not args.skip_tests:
        subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s",
                        str(SCRIPTS), "-p", "test_*.py", "-v"], cwd=REPO, check=True)
    if not args.skip_doctor:
        result = subprocess.run([sys.executable, "-B", str(SCRIPTS / "team.py"), "doctor"], cwd=REPO)
        if result.returncode:
            print("安装已保留，doctor 未通过。按 README 迁移 agent-cast，核对 codex 与 antigravity 成员后重查。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"操作未完成，请核对现场与备份清单。{exc}")
