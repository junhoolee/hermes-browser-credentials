"""Read-only proof why the unchanged full-suite safety fixture is incompatible.

Does not invoke _snapshot or install a bypass. Does not open the probe for writing.
"""
import hashlib
import json
import os
import runpy
from pathlib import Path

os.environ["BROWSER_CREDENTIALS_HERMES_AGENT_DIR"] = str(Path.cwd())
fixture = Path("tests/conftest.py")
ns = runpy.run_path(str(fixture))
probe = str(Path(os.environ["TMPDIR"]) / "backend-safety-probe-never-written")
try:
    ns["_audit_hook"]("open", (probe, "w", os.O_WRONLY | os.O_CREAT))
except ns["RealHermesWrite"] as exc:
    print(json.dumps({"fixture_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
                      "scratch_write_guard": "blocked", "guard_message": str(exc),
                      "snapshot_invoked": False, "full_pytest": "not_run_scope_block",
                      "reason": "autouse snapshot enumerates every real profile; scratch writes under real ~/.hermes are forbidden"}))
else:
    raise AssertionError("expected unchanged real-home guard to reject mandatory scratch path")
