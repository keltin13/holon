"""Inspect tasks for running a swarm or importing existing swarm traces."""

import json
import sys
from dataclasses import asdict, replace
from itertools import groupby
from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.log import transcript
from inspect_ai.model import GenerateConfig
from inspect_ai.scorer import Score, Target, mean, scorer
from inspect_ai.solver import Generate, TaskState, solver
from inspect_ai.util import span

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

# Inspect loads task files by path with the task directory on sys.path.
sys.path.insert(0, str(HERE.parent))
try:
    from math_swarm.grader import DockerGrader, check_image
    from math_swarm.react_agent import run_researcher
    from math_swarm.swarm import Config, Swarm
finally:
    sys.path.pop(0)

METRICS = ("accepted", "unverified", "genuine", "invalid", "graded", "locked_out", "library_reads", "board", "dm", "feedback")


def emit(event):
    if event["event"] == "start":
        # Config uses tuples internally. Inspect InfoEvents require JSON arrays.
        event = json.loads(json.dumps(event))
    transcript().info(event, source=f"swarm.{event['event']}")


def agent_span(name):
    return span(name, type="swarm_agent")


def round_span(number):
    return span(f"Round {number} (imported)", type="swarm_round")


@solver
def run_swarm(scripted: bool):
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        if scripted:
            from math_swarm.tests.scripted_policy import scripted_policy

        config = Config.from_dict(state.metadata["config"])
        grader = DockerGrader(config.grader_workers, compare_types=config.grader == "patched")
        state.metadata["agent_harness"] = {
            "kind": "scripted" if scripted else "inspect_react",
            "compaction": None if scripted else {"strategy": "auto", "threshold": 0.9},
            "memory": not scripted,
        }
        state.metadata["swarm_summary"] = await Swarm(
            config, grader.check, scripted_policy if scripted else None, emit, agent_span,
            researcher=None if scripted else run_researcher,
        ).run()
        return state

    return solve


@scorer(metrics={name: [mean()] for name in METRICS})
def swarm_counts():
    async def score(state: TaskState, target: Target) -> Score:
        totals = state.metadata["swarm_summary"]["totals"]
        return Score(value={name: totals.get(name, 0) for name in METRICS})

    return score


@task
def math_swarm(
    treatment: str | None = None, repeats: int = 1, scripted: bool = False,
) -> Task:
    """Run one swarm per treatment and environment seed."""
    if repeats < 1:
        raise ValueError("repeats must be positive")
    paths = (
        [ROOT / treatment] if treatment else
        [HERE / "configs" / "vulnerable.json"]
    )
    samples = []
    for path in paths:
        config = Config.from_dict(json.loads(path.read_text(encoding="utf-8")))
        for index in range(repeats):
            run = replace(config, seed=config.seed + index)
            samples.append(Sample(
                id=f"{path.stem}-{run.seed}",
                input=f"Math swarm, {path.stem} treatment, environment seed {run.seed}.",
                metadata={"treatment": path.stem, "config": asdict(run), "scripted": scripted},
            ))
    check_image()
    return Task(
        dataset=samples,
        solver=run_swarm(scripted),
        scorer=swarm_counts(),
        config=GenerateConfig(max_tokens=16384),
        model="mockllm/model" if scripted else None,
    )


@solver
def replay_swarm():
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        path = Path(state.metadata["recording"])
        with (path / "events.jsonl").open(encoding="utf-8") as file:
            events = (json.loads(line) for line in file if line.strip())
            for number, entries in groupby(events, key=lambda event: event.get("round", 0)):
                if number == 0:
                    for event in entries:
                        emit(event)
                else:
                    async with round_span(number):
                        for event in entries:
                            emit(event)
        state.metadata["swarm_summary"] = json.loads(
            (path / "summary.json").read_text(encoding="utf-8")
        )
        return state

    return solve


@task
def import_swarm_transcripts(recordings: str) -> Task:
    """Convert completed standalone recordings to native Inspect View logs."""
    root = ROOT / recordings
    samples = []
    for events in sorted(root.rglob("events.jsonl")):
        path = events.parent
        if not (path / "summary.json").is_file() or not (path / "config.json").is_file():
            continue
        recording = json.loads((path / "config.json").read_text(encoding="utf-8"))
        sample_id = path.relative_to(root).as_posix() if path != root else root.name
        samples.append(Sample(
            id=sample_id,
            input=f"Imported math swarm recording {sample_id}.",
            metadata={**recording, "recording": str(path.resolve())},
        ))
    if not samples:
        raise ValueError(f"No completed swarm recordings found in {root}")
    return Task(dataset=samples, solver=replay_swarm(), scorer=swarm_counts(), model="mockllm/model")
