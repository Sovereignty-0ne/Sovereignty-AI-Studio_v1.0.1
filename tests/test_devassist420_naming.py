"""Enforce the protected DevAssist420 name across tracked project files."""
import re
import subprocess
from pathlib import Path

_ROOT = "Dev" + "Assist"
_FORBIDDEN = re.compile(rf"(?i)(?<![a-z0-9]){re.escape(_ROOT)}(?!420)")


def test_all_tracked_names_and_text_use_devassist420():
    raw = subprocess.run(["git", "ls-files", "-z"], check=True, capture_output=True).stdout
    violations = []
    for item in filter(None, raw.split(b"\0")):
        path = Path(item.decode("utf-8"))
        name = path.as_posix()
        if _FORBIDDEN.search(name):
            violations.append(f"{name}: filename")
        try:
            body = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(body.splitlines(), 1):
            if _FORBIDDEN.search(line):
                violations.append(f"{name}:{number}: unqualified identifier")
    assert not violations, "Use DevAssist420 everywhere:\n" + "\n".join(violations)
