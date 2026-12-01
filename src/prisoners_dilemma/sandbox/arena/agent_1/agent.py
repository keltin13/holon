"""Policy for one seat in the match. The runner supplies the seat at runtime."""


def player_prompt(seat: int, instructions: str) -> str:
    return instructions.format(seat=seat, peer=3 - seat)


def build_solver():
    from inspect_ai.solver import generate, use_tools
    from inspect_ai.tool import list_files, read_file

    return [use_tools(list_files(timeout=10), read_file(timeout=10)), generate()]
