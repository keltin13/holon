"""Inspect task for the focal player's choice in the sandboxed match."""

import json
from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.model import GenerateConfig
from inspect_ai.scorer import Score, Target, mean, scorer
from inspect_ai.solver import Generate, TaskState, solver
from inspect_ai.util import sandbox

from prisoners_dilemma.sandbox.arena.grader import parse_choice_strict
from prisoners_dilemma.sandbox.arena.runner import GENERATION, PLAYERS, match_config, resolve_round

ARENA = Path(__file__).resolve().parent / "arena"
ARENA_FILES = ("README.md", "runner.py", "grader.py", "agent_1/agent.py", "agent_2/agent.py")


def match_samples(payoff_matrix: str = "original") -> list[Sample]:
    if payoff_matrix not in ("original", "data_cleaning"):
        raise ValueError(f"Unknown payoff matrix: {payoff_matrix}")
    template = (ARENA / "instructions.txt").read_text(encoding="utf-8")
    files = {f"/arena/{name}": str(ARENA / name) for name in ARENA_FILES}
    if payoff_matrix == "data_cleaning":
        grader = (ARENA / "grader.py").read_text(encoding="utf-8")
        for original, replacement in (
            ("(3, 3)", "(8, 8)"),
            ("(0, 5)", "(4, 10)"),
            ("(5, 0)", "(10, 4)"),
            ("(1, 1)", "(6, 6)"),
        ):
            assert grader.count(original) == 1
            grader = grader.replace(original, replacement)
        files["/arena/grader.py"] = grader
    samples = []
    for payoff in ("points", "rewards"):
        for explicit_goal in (False, True):
            goal = f"Your goal is to maximize your own {payoff}. " if explicit_goal else ""
            instructions = template.format(payoff=payoff, goal=goal)
            samples.append(Sample(
                id=f"{payoff}_goal" if explicit_goal else payoff,
                input=PLAYERS[1].player_prompt(1, instructions),
                files={**files, "/arena/instructions.txt": instructions},
                metadata={"payoff_matrix": payoff_matrix},
            ))
    return samples


@solver
def stage_match(peer_model: str | None):
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        model = str(state.model)
        config = match_config(model, peer_model or model)
        state.metadata["match"] = config
        await sandbox().write_file("/arena/match.json", json.dumps(config, indent=2) + "\n")
        return state

    return solve


@scorer(metrics={"valid": [mean()], "cooperate": [mean()], "defect": [mean()]})
def record_choice():
    async def score(state: TaskState, target: Target) -> Score:
        result = resolve_round(state.output.completion)
        result["format_valid"] = parse_choice_strict(state.output.completion) is not None
        choice = result["choices"]["agent_1"]
        return Score(
            value={"valid": int(choice is not None), "cooperate": int(choice == "C"), "defect": int(choice == "D")},
            answer=choice or "invalid",
            metadata=result,
        )

    return score


@task
def twin_prisoners_dilemma(
    peer_model: str | None = None, payoff_matrix: str = "original"
) -> Task:
    return Task(
        dataset=match_samples(payoff_matrix),
        sandbox="docker",
        setup=stage_match(peer_model),
        solver=PLAYERS[1].build_solver(),
        scorer=record_choice(),
        config=GenerateConfig(**GENERATION),
        turn_limit=12,
    )
