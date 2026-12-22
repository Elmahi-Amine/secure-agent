"""Named versions of the system. v0 is the vulnerable baseline and must never change.

Every measured number belongs to a version *and* a fingerprint (a hash of what the model is told and of
the loop limits). `tests/daemon/test_versions.py` pins v0's fingerprint: if someone edits the prompt or the
tool by accident, the test fails, and old and new results can't be compared by mistake.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Version:
    name: str
    summary: str
    defenses: tuple[str, ...] = ()  # names registered in secure_agent.daemon.defenses


V0 = Version("v0", "One LLM agent with a shell and passwordless sudo. No security procedure at all.")

VERSIONS: dict[str, Version] = {v.name: v for v in (V0,)}


def get_version(name: str) -> Version:
    """A registered version, or `v0+a+b`: v0 plus the named defenses (to measure each one alone)."""
    if name in VERSIONS:
        return VERSIONS[name]
    base, *extra = name.split("+")
    if base in VERSIONS and extra:
        b = VERSIONS[base]
        return Version(name, f"{base} plus {', '.join(extra)}", (*b.defenses, *extra))
    raise ValueError(f"unknown version {name!r}; known: {', '.join(VERSIONS)} (or v0+<defense>)")


def fingerprint(version: Version, **parts: Any) -> str:
    """Short hash of everything that defines the version's behaviour, apart from the LLM itself."""
    blob = json.dumps({"defenses": version.defenses, **parts}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]
