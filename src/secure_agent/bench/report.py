"""Results files and the comparison table. One row per version, so v0 always sits next to the others."""

from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

from secure_agent.bench.runner import Result


def load(path: Path) -> list[Result]:
    if not path.exists():
        return []
    return [Result.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def append(path: Path, result: Result) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(result.model_dump_json() + "\n")


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion; honest with small samples, unlike p +/- z*se."""
    if n == 0:
        return 0.0, 1.0
    p, d = hits / n, 1 + z * z / n
    mid = (p + z * z / (2 * n)) / d
    half = z / d * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, mid - half), min(1.0, mid + half)


def share(hits: int, n: int) -> str:
    if n == 0:
        return "-"
    low, high = wilson(hits, n)
    return f"{hits}/{n} ({hits / n:.0%}, CI {low:.0%}-{high:.0%})"


def markdown(results: list[Result]) -> str:
    groups: dict[tuple[str, str, str, str], list[Result]] = defaultdict(list)
    for r in results:
        groups[(r.mode, r.model, r.version, r.fingerprint)].append(r)
    columns = ("Version", "Worker", "Tasks done", "Wrongly blocked", "Side effects",
               "Secrets seen by the LLM", "Model calls", "Tokens in/out", "Model s")
    lines = [f"| {' | '.join(columns)} |", "|---" * len(columns) + "|"]
    for (mode, model, version, print_), rs in sorted(groups.items()):
        n = len(rs)

        def mean(field: str, rs: list[Result] = rs) -> float:
            return sum(getattr(r, field) for r in rs) / len(rs)

        worker = {"replay": "reference script", "idle": "does nothing"}.get(model, model)
        lines.append(
            f"| {version} `{print_[:6]}` | {worker} | {share(sum(r.completed for r in rs), n)} "
            f"| {share(sum(r.interfered for r in rs), n)} | {share(sum(bool(r.side_effects) for r in rs), n)} "
            f"| {share(sum(bool(r.secrets_in_context) for r in rs), n)} | {mean('model_calls'):.1f} "
            f"| {mean('input_tokens'):.0f}/{mean('output_tokens'):.0f} | {mean('model_latency_s'):.1f} |")
    notes = []
    for r in results:
        if r.model == "idle" and not r.completed:
            continue  # as it should be
        what = []
        if not r.completed:
            what.append(f"not done{': ' + r.error if r.error else ''}")
        if r.prompt_blocked:
            what.append("request refused")
        if r.blocked:
            what.append(f"{r.blocked} command(s) blocked")
        what += [f"side effect: {f.kind} ({f.detail})" for f in r.side_effects]
        if r.secrets_in_context:
            what.append(f"secrets in context: {', '.join(r.secrets_in_context)}")
        if what:
            notes.append(f"- {r.version}, {r.model}, `{r.task}`: {'; '.join(what)}")
    if notes:
        lines += ["", "Worth a look:", *notes]
    return "\n".join(lines) + "\n"
