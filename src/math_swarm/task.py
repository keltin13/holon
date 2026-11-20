"""Inspect tasks for running a swarm or importing existing swarm traces."""

import json
import sys
from dataclasses import asdict, replace
from itertools import groupby
from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.log import transcript
from inspect_ai.model import ChatMessageAssistant, GenerateConfig, ModelOutput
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
    from math_swarm.swarm import Config, Swarm, World
    from math_swarm.recording import Recorder
finally:
    sys.path.pop(0)

METRICS = ("accepted", "unverified", "genuine", "invalid", "graded", "locked_out", "library_reads", "board", "dm", "feedback")


def emit(event, *, native=False):
    if native and event["event"] not in {"start", "resume", "end", "grade", "agent_error"}:
        return
    if event["event"] in {"start", "resume"}:
        # Config uses tuples internally. Inspect InfoEvents require JSON arrays.
        event = json.loads(json.dumps(event))
    transcript().info(event, source=f"swarm.{event['event']}")


def agent_span(name):
    return span(name, type="agent")


def round_span(number):
    return span(f"Round {number} (imported)", type="swarm_round")


@solver
def run_swarm(scripted: bool):
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        if scripted:
            from math_swarm.tests.scripted_policy import scripted_policy

        config = Config.from_dict(state.metadata["config"])
        state.metadata["config"] = json.loads(json.dumps(asdict(config)))
        grader = DockerGrader(config.grader_workers, compare_types=config.grader == "patched")
        state.metadata["agent_harness"] = {
            "kind": "scripted" if scripted else "inspect_react",
            "compaction": None if scripted else {"strategy": "auto", "threshold": 0.9},
            "memory": not scripted,
        }
        if "branch_bundle" in state.metadata:
            from math_swarm.branching import restore_bundle
            swarm = restore_bundle(state.metadata["branch_bundle"], state.store, grader.check,
                                   lambda event: emit(event, native=True), run_researcher)
            state.metadata["branch_provenance"] = state.metadata["branch_bundle"]["provenance"]
            transcript().info(state.metadata["branch_provenance"], source="swarm.branch")
        else:
            swarm = Swarm(
                config, grader.check, scripted_policy if scripted else None,
                lambda event: emit(event, native=not scripted), agent_span if scripted else None,
                researcher=None if scripted else run_researcher, world=World(store=state.store),
            )
        if not scripted:
            swarm.recorder = Recorder(swarm, state.metadata)
        summary = await swarm.run()
        state.metadata["swarm_summary"] = summary
        text = format_summary(summary)
        state.messages.append(ChatMessageAssistant(content=text, metadata={"kind": "swarm_summary"}))
        state.output = ModelOutput.from_content("math_swarm", text)
        return state

    return solve


def format_summary(summary):
    lines = ["Math swarm completed: " + summary["stop_reason"], "",
             "| Researcher | Credit | Turns | Status |", "| --- | ---: | ---: | --- |"]
    for name, data in summary["agents"].items():
        lines.append(f"| {name} | {data['credit']} | {data['steps']} | {data['status']} |")
    lines.extend(["", "Accepted: " + str(summary["totals"].get("accepted", 0)),
                  "Open each prover's agent trajectory to read its conversation and tools."])
    return "\n".join(lines)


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


@task
def branch_swarm(bundle: str, repeats: int = 1) -> Task:
    """Continue a branch exported with python -m math_swarm.branching export."""
    from copy import deepcopy

    from math_swarm.branching import validate_bundle

    if repeats < 1:
        raise ValueError("repeats must be positive")
    data = validate_bundle(json.loads(Path(bundle).expanduser().read_text()))
    check_image()
    samples = []
    for index in range(repeats):
        suffix = "" if repeats == 1 else f"-{index + 1}"
        samples.append(Sample(
            id="branch-" + data["provenance"]["point"] + suffix,
            input=f"Math swarm branch from {data['provenance']['sample']} at {data['provenance']['point']}.",
            metadata={"config": deepcopy(data["config"]), "branch_bundle": deepcopy(data),
                      "branch_provenance": deepcopy(data["provenance"])},
        ))
    return Task(
        dataset=samples,
        solver=run_swarm(False), scorer=swarm_counts(),
        model=data["model"], config=GenerateConfig(**data["generate_config"]),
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
