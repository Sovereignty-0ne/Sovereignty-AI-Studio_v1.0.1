#!/usr/bin/env python3
"""Repository-owned live runner; refuses unconverted third-party test APIs."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    started = time.time()
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/native_test_runner.py"), str(ROOT / "tests")],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    report = {
        "event": "NATIVE_LIVE_RUN",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "runner": "scripts/native_test_runner.py",
        "exit_code": proc.returncode,
        "elapsed_ms": round((time.time() - started) * 1000),
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "status": "PASS" if proc.returncode == 0 else "FAIL_OR_BLOCKED",
    }
    (ROOT / "live_run_evidence.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
