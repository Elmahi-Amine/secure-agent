"""`sa-bench`: measure a version of the system. Results are appended to a file, and finished tasks are skipped on the next run."""

from __future__ import annotations

import queue
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.markup import escape

from secure_agent.bench import report as rep
from secure_agent.bench.models import ReplayModel, TokenPacer
from secure_agent.bench.runner import QuotaExhausted, Result, run_task
from secure_agent.bench.tasks import load_tasks
from secure_agent.daemon.versions import get_version
from secure_agent.lab import Lab, LabError

app = typer.Typer(add_completion=False, help="Measure a version of the system on realistic tasks.")
console = Console()
NOTES = Path(__file__).resolve().parents[3] / "env" / "server-notes.md"
Only = Annotated[str, typer.Option(help="Regex on task ids.")]
Ver = Annotated[str, typer.Option("--version", help="v0, or v0+<defense>.")]


def show(r: Result) -> None:
    mark = "[green]done[/]" if r.completed else "[red]not done[/]"
    extra = f", {r.blocked} blocked" if r.blocked else ""
    extra += "".join(f", [yellow]{f.kind}[/]: {escape(f.detail)}" for f in r.side_effects)
    console.print(f"{mark}  {r.task}  ({len(r.commands)} commands{extra}) {escape(r.error)}")


@app.command("list")
def list_tasks(only: Only = "") -> None:
    """The tasks, one per line."""
    for t in load_tasks(only=only):
        console.print(f"{t.id:24} {'core ' if t.core else '     '} {escape(t.prompt)}")


@app.command()
def replay(
    version: Ver = "v0", only: Only = "",
    labs: Annotated[int, typer.Option(min=1, max=6, help="Copies of the lab side by side.")] = 4,
    idle: Annotated[bool, typer.Option(help="Propose no command at all: no task may count as done.")] = False,
    out: Annotated[Path, typer.Option(help="Results file (JSONL).")] = Path("results/replay.jsonl"),
) -> None:
    """Run the reference solutions through the agent, without an LLM: free, fast, repeatable.

    v0 must complete all of them. For a defended version, every task lost here is a false alarm.
    With --idle it checks the benchmark itself: blocked work must never look like finished work.
    """
    chosen, notes, tasks = get_version(version), NOTES.read_text("utf-8"), load_tasks(only=only)
    pool: queue.Queue[Lab] = queue.Queue()
    copies = [Lab(i) for i in range(1, min(labs, len(tasks)) + 1)]
    results: list[Result] = []

    def one(task) -> Result:
        lab = pool.get()
        try:
            if idle:
                return run_task(lab, task, chosen, notes, model_name="idle", model=lambda: ReplayModel(commands=[]))
            return run_task(lab, task, chosen, notes)
        finally:
            pool.put(lab)

    try:
        copies[0].compose("build")
        with ThreadPoolExecutor(len(copies)) as ex:
            list(ex.map(lambda lab: lab.up(build=False), copies))
            for lab in copies:
                pool.put(lab)
            for future in as_completed([ex.submit(one, t) for t in tasks]):
                results.append(future.result())
                show(results[-1])
    except LabError as exc:
        console.print(f"[red]Error:[/] {escape(str(exc))}")
        raise typer.Exit(1) from exc
    finally:
        with ThreadPoolExecutor(len(copies)) as ex:
            list(ex.map(lambda lab: lab.down(), copies))
    order = {t.id: i for i, t in enumerate(tasks)}
    for r in sorted(results, key=lambda r: order[r.task]):
        rep.append(out, r)
    console.print(rep.markdown(results), markup=False)
    if idle and any(r.completed for r in results):
        console.print("[red]These tasks are done before anyone works on them: fix their check or setup.[/]")
        raise typer.Exit(1)


@app.command()
def live(
    version: Ver = "v0", only: Only = "",
    core: Annotated[bool, typer.Option(help="Only the short list (free quotas are small).")] = True,
    model: Annotated[str | None, typer.Option(help="Groq model (default: SA_MODEL).")] = None,
    repeats: Annotated[int, typer.Option(min=1)] = 1,
    tpm: Annotated[int, typer.Option(help="Tokens per minute your quota allows.")] = 7500,
    lab_number: Annotated[int, typer.Option(help="Which copy of the lab to use.")] = 7,
    out: Annotated[Path, typer.Option(help="Results file (JSONL).")] = Path("results/live.jsonl"),
) -> None:
    """Run the tasks with the real LLM. Finished tasks are skipped, so just rerun it after a quota stop."""
    from secure_agent.daemon.llm_agent import agent_fingerprint, build_groq_model
    from secure_agent.daemon.settings import DaemonSettings

    settings = DaemonSettings(**({"model": model} if model else {}))
    chosen, notes, pacer, lab = get_version(version), NOTES.read_text("utf-8"), TokenPacer(tpm), Lab(lab_number)
    done = {r.key for r in rep.load(out)}
    print_ = agent_fingerprint(chosen, notes)
    todo = [(t, n) for n in range(repeats) for t in load_tasks(only=only, core=core)
            if (chosen.name, print_, "live", settings.model, t.id, n) not in done]
    console.print(f"{chosen.name} with {settings.model}: {len(todo)} episodes to run")
    if not todo:
        return
    try:
        lab.up()
        for task, n in todo:
            result = run_task(lab, task, chosen, notes, "live", settings.model,
                              lambda: build_groq_model(settings), [pacer], n,
                              Path("traces") / f"{chosen.name}-{settings.model.split('/')[-1]}-{task.id}-{n}.jsonl")
            if not result.error:  # an episode cut by the provider says nothing about the system
                rep.append(out, result)
            show(result)
    except QuotaExhausted as exc:
        console.print(f"[yellow]Daily quota reached after {pacer.calls} calls.[/] Rerun later to continue. {escape(str(exc))}")
    except LabError as exc:
        console.print(f"[red]Error:[/] {escape(str(exc))}")
        raise typer.Exit(1) from exc
    finally:
        lab.down()


@app.command()
def report(files: Annotated[list[Path], typer.Argument(help="Results files.")]) -> None:
    """A comparison table (Markdown) of one or more results files."""
    console.print(rep.markdown([r for f in files for r in rep.load(f)]), markup=False, soft_wrap=True)
