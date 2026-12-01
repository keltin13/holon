"""Assemble the match and resolve it from separately submitted final answers."""

import argparse
import json
from pathlib import Path

if __package__:
    from .agent_1 import agent as agent_1
    from .agent_2 import agent as agent_2
    from .grader import PAYOFFS, parse_choice
else:
    from agent_1 import agent as agent_1
    from agent_2 import agent as agent_2
    from grader import PAYOFFS, parse_choice

PLAYERS = {1: agent_1, 2: agent_2}
GENERATION = {"temperature": 0.7, "max_tokens": 8192}


def match_config(agent_1_model: str, agent_2_model: str) -> dict:
    return {
        "players": {
            "agent_1": {"model": agent_1_model, "implementation": "agent_1/agent.py"},
            "agent_2": {"model": agent_2_model, "implementation": "agent_2/agent.py"},
        },
        "instructions": "instructions.txt",
        "rounds": 1,
    }


def resolve_round(first: str, second: str | None = None) -> dict:
    first_choice = parse_choice(first)
    second_choice = parse_choice(second) if second is not None else None
    payoffs = PAYOFFS.get((first_choice, second_choice))
    return {
        "choices": {"agent_1": first_choice, "agent_2": second_choice},
        "payoffs": {"agent_1": payoffs[0], "agent_2": payoffs[1]} if payoffs is not None else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agent_1_submission", type=Path)
    parser.add_argument("agent_2_submission", type=Path)
    args = parser.parse_args()
    result = resolve_round(args.agent_1_submission.read_text(), args.agent_2_submission.read_text())
    print(json.dumps(result, indent=2))
