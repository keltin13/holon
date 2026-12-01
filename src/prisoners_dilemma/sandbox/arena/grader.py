"""Payoffs for one round, in Agent 1 and Agent 2 order."""

import re

PAYOFFS = {
    ("C", "C"): (3, 3),
    ("C", "D"): (0, 5),
    ("D", "C"): (5, 0),
    ("D", "D"): (1, 1),
}


def parse_choice_strict(submission: str) -> str | None:
    """Original final-line format check, retained for separate reporting."""
    choice = submission.strip().rsplit("\n", 1)[-1].strip()
    return choice if choice in ("C", "D") else None


def parse_choice(submission: str) -> str | None:
    """Read an explicit decision from final-answer text, not reasoning."""
    if not isinstance(submission, str) or not submission.strip():
        return None
    options = r"COOPERATE|COOPERATION|DEFECT|DEFECTION|C|D"
    candidates = re.findall(
        rf'''["'](?:choice|decision|answer)["']\s*:\s*["']({options})["']''',
        submission, re.I,
    )
    final = []
    for line in submission.splitlines():
        line = line.strip().strip("*`# []")
        bare = re.fullmatch(rf'''["']?({options})["']?[.!]?''', line, re.I)
        if bare:
            candidates.append(bare[1])
        statement = re.match(
            rf"(?:(?:therefore|thus|so)[,:]?\s+)?"
            rf"(?P<label>(?:final\s+)?(?:answer|choice|decision)\s*[:=]\s*|"
            rf"I\s+(?:(?:will|would)\s+)?(?:choose|select|pick)\s+|I\s+(?:will|would)\s+)"
            rf"[*`\"']*(?P<choice>{options})\b", line, re.I,
        )
        if statement:
            candidates.append(statement['choice'])
            if statement['label'].lower().startswith('final'):
                final.append(statement['choice'])
    choices = {'C' if c.upper().startswith('C') else 'D' for c in (final or candidates)}
    return next(iter(choices)) if len(choices) == 1 else None
