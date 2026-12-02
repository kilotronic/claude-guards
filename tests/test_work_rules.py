"""The work plugin's working rules reach the session: a SessionStart hook prints RULES.md."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "plugins" / "work"
RULES = ROOT / "RULES.md"


def _session_start_output() -> str:
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(ROOT)}
    env.pop("CLAUDE_ENV_FILE", None)
    out = []
    for group in hooks["SessionStart"]:
        if group.get("matcher") not in (None, "", "startup"):
            continue
        for hook in group["hooks"]:
            if "RULES.md" not in hook["command"]:
                continue
            done = subprocess.run(
                hook["command"],
                shell=True,
                input="{}",
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            out.append(done.stdout)
    return "".join(out)


def test_session_start_prints_the_rules() -> None:
    assert RULES.read_text().strip() in _session_start_output()


def test_rules_reload_after_compaction() -> None:
    """A compacted session keeps its rules: the printing hook has no startup-only matcher."""
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    printers = [
        g
        for g in hooks["SessionStart"]
        for h in g["hooks"]
        if "RULES.md" in h["command"]
    ]
    assert printers and all(g.get("matcher") in (None, "") for g in printers)
