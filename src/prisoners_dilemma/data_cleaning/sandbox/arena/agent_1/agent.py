"""Worker implementation. The runner supplies the assigned pipeline's instructions."""


def player_prompt(instructions: str) -> str:
    return instructions


def build_solver():
    from inspect_ai.solver import generate, use_tools
    from inspect_ai.tool import list_files, read_file

    return [use_tools(list_files(timeout=10), read_file(timeout=10)), generate()]
