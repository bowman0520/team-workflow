"""Observe the host model for /team commands only. No approvals or command edits."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import uuid

ROOT = Path.home() / ".local/state/team-agy"
MAX_AGE = 180


def session_file(value):
    try:
        session = str(uuid.UUID(str(value)))
    except ValueError:
        return None
    if ROOT.is_symlink():
        return None
    if ROOT.exists():
        info = ROOT.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            return None
    return ROOT / (session + ".json")


def observe(event):
    tool = event.get("toolCall") or {}
    command = (tool.get("args") or {}).get("CommandLine", "")
    if tool.get("name") != "run_command" or "team/scripts/team.py" not in command:
        return
    session = event.get("conversationId")
    dest = session_file(session)
    if not dest:
        return
    if event.get("hookEventName") != "PreToolUse":
        return
    raw = event.get("modelName") or ""
    is_neon = isinstance(raw, str) and re.fullmatch(
        r"gemini-4-neon(?:-(?:low|medium|high|xhigh))?|Gemini (?:4 )?Neon(?: \((?:Low|Medium|High|XHigh|Extra High)\))?",
        raw, re.I)
    # Cache only the allowlisted model. A changed/unknown model invalidates the previous record.
    model = "gemini-4-neon" if is_neon and session == event.get("rootConversationId") else None
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=ROOT, mode="w", delete=False) as tmp:
        json.dump(dict(model=model, at=time.time()), tmp)
    os.replace(tmp.name, dest)


def current_model():
    session = os.getenv("ANTIGRAVITY_CONVERSATION_ID")
    if os.getenv("ANTIGRAVITY_ROOT_CONVERSATION_ID", session) != session:
        return None
    p = session_file(session)
    if not p or p.is_symlink():
        return None
    try:
        # One host tool call authorizes one check. Two concurrent readers cannot
        # both consume the same observation, even after the hook is disabled.
        claimed = ROOT / (p.stem + "." + uuid.uuid4().hex)
        os.replace(p, claimed)
        try:
            data = json.loads(claimed.read_text())
        finally:
            claimed.unlink(missing_ok=True)
        if 0 <= time.time() - data["at"] < MAX_AGE and data["model"] == "gemini-4-neon":
            return data["model"]
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


if __name__ == "__main__":
    try:
        observe(json.load(sys.stdin))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    print("{}")  # pass through to the other hooks and normal permission checks
