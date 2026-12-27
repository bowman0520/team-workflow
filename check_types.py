"""Check the snapshot's runtime and restore tools. Only exact existing diagnostics are allowed."""
from pathlib import Path
import subprocess
import sys

sources = ["restore.py", "test_restore.py", "check_types.py"]
sources.extend("skills/team/scripts/" + name + ".py"
               for name in ("agy_session", "install", "team", "team_cast", "team_review"))
result = subprocess.run([sys.executable, "-m", "mypy", "--python-version=3.9",
                         "--check-untyped-defs", "--no-error-summary", "--no-pretty",
                         "--no-color-output", *sources], capture_output=True, text=True)
if result.stderr or result.returncode not in (0, 1) or (result.returncode and not result.stdout):
    sys.exit(result.stderr or "mypy failed")
actual = sorted(result.stdout.splitlines())
baseline = sorted(Path("mypy-baseline.txt").read_text().splitlines())
if actual != baseline:
    print(result.stdout)
    sys.exit("Type diagnostics changed. Fix new errors and remove resolved entries from mypy-baseline.txt.")
print(f"Type check completed with {len(actual)} existing diagnostics.")
