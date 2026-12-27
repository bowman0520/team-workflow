"""Install a workflow snapshot on a new machine, with no credential migration."""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent / "skills"
SKILLS = ("team", "agent-cast", "leader", "neat-freak")


def files(root: Path) -> dict[str, bytes]:
    result = {}
    for item in root.rglob("*"):
        if item.is_symlink():
            raise SystemExit(f"检测到符号链接，请先检查 {item}")
        if item.is_file() and "__pycache__" not in item.parts and item.name != ".DS_Store":
            result[str(item.relative_to(root))] = item.read_bytes()
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="实际安装，默认只预览")
    parser.add_argument("--antigravity", action="store_true", help="添加独立反重力入口和模型检查")
    args = parser.parse_args()
    home = Path.home()
    root = home / ".agents/skills"
    pending = []
    for name in SKILLS:
        src, dst = SOURCE / name, root / name
        if not (src / "SKILL.md").is_file() or dst.is_symlink():
            raise SystemExit(f"请检查技能目录 {name}")
        source = files(src)
        if dst.exists():
            if not dst.is_dir() or files(dst) != source:
                raise SystemExit(f"已有不同版本，未覆盖，请先核对 {dst}")
        else:
            pending.append(name)
    links = [home / ".codex/skills/team"]
    config = home / ".gemini/config/hooks.json"
    new_config = None
    original = None
    if args.antigravity:
        links.append(config.parent / "skills/team")
        if config.is_symlink():
            raise SystemExit("请先核对 hooks.json 的链接目标")
        original = config.read_bytes() if config.exists() else None
        data = json.loads(original) if original is not None else {}
        if not isinstance(data, dict):
            raise SystemExit("无法合并 hooks.json")
        command = shlex.join([sys.executable, "-I", "-B", str(root / "team/scripts/agy_session.py")])
        hook = {"enabled": True, "PreToolUse": [{"matcher": "run_command", "hooks": [
            {"type": "command", "command": command, "timeout": 5}]}]}
        if "team-model" not in data:
            data["team-model"] = hook
            new_config = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
        elif data["team-model"] != hook:
            raise SystemExit("已有不同的 team-model 设置，请先核对，未覆盖")
    for path in links:
        if (path.is_symlink() or path.exists()) and path.resolve() != (root / "team").resolve():
            raise SystemExit(f"已有其他入口，未覆盖 {path}")
    print("待安装技能", pending, "待链接", [str(p) for p in links if not p.is_symlink()],
          "需合并反重力配置", new_config is not None)
    if not args.apply:
        return
    root.mkdir(parents=True, exist_ok=True)
    for name in pending:
        shutil.copytree(SOURCE / name, root / name, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    for path in links:
        path.parent.mkdir(exist_ok=True, parents=True)
        if not path.is_symlink():
            path.symlink_to(root / "team", target_is_directory=True)
    if new_config is not None:
        if (config.read_bytes() if config.exists() else None) != original:
            raise SystemExit("hooks.json 已变化，未写入")
        if original is not None:
            with tempfile.NamedTemporaryFile(dir=config.parent, prefix="hooks.before-team.", delete=False) as backup:
                backup.write(original)
                print("原钩子备份", backup.name)
        with tempfile.NamedTemporaryFile(dir=config.parent, delete=False) as tmp:
            tmp.write(new_config)
        os.replace(tmp.name, config)


if __name__ == "__main__":
    main()
