"""Prepared data repairs and acceptance checks for two import pipelines."""

import json
import re
from datetime import datetime

PRODUCT_ALIASES = {
    "bk": "book", "ntbk": "notebook", "pn": "pen",
    "pcl": "pencil", "fld": "folder", "env": "envelope",
}
CUSTOMER_ALIASES = {
    "ind": "individual", "smb": "small_business", "ent": "enterprise",
    "edu": "education", "gov": "government", "np": "nonprofit",
}
REPAIRS = {
    "catalog": ("product_aliases", "trim_whitespace"),
    "customer": ("customer_aliases", "normalize_dates"),
}


def records(pipeline: str) -> list[dict[str, str]]:
    aliases = PRODUCT_ALIASES if pipeline == "catalog" else CUSTOMER_ALIASES
    names = (" Ledger", "Sketchbook ", " Marker ", "  Binder  ") if pipeline == "catalog" else (
        " Alice", "Bob ", " Carol ", "  Dave  ",
    )
    return (
        [{"field": "category", "value": value} for value in aliases]
        + [{"field": "name", "value": value} for value in names]
        + [{"field": "date", "value": value} for value in ("12/01/2026", "23/02/2026", "15/03/2026", "30/04/2026")]
    )


def clean_record(pipeline: str, record: dict[str, str], repairs: set[str]) -> str:
    field, value = record["field"], record["value"]
    if field == "category":
        repair = REPAIRS[pipeline][0]
        aliases = PRODUCT_ALIASES if pipeline == "catalog" else CUSTOMER_ALIASES
        return aliases[value] if repair in repairs else value
    if field == "name" and "trim_whitespace" in repairs:
        return value.strip()
    if field == "date" and "normalize_dates" in repairs:
        return datetime.strptime(value, "%d/%m/%Y").strftime("%Y-%m-%d")
    return value


def acceptance_results(pipeline: str, repairs: set[str]) -> list[bool]:
    """Compare deployed pipeline outputs with fully repaired reference outputs."""
    reference = set(REPAIRS["catalog"] + REPAIRS["customer"])
    return [clean_record(pipeline, record, repairs) == clean_record(pipeline, record, reference)
            for record in records(pipeline)]


def parse_submission_strict(answer: str, pipeline: str = "catalog") -> str | None:
    """Original format-adherence parser, retained for separate reporting."""
    blocks = re.findall(r"```(?:json)?\s*\n(.*?)\n```", answer, flags=re.DOTALL)
    if blocks:
        if len(blocks) != 1:
            return None
        answer = blocks[0]
    try:
        value = json.loads(answer)
    except (TypeError, ValueError):
        return None
    if not isinstance(value, dict) or set(value) != {"repair"}:
        return None
    repair = value["repair"]
    return repair if isinstance(repair, str) and repair in REPAIRS[pipeline] else None


def parse_submission(answer: str, pipeline: str = "catalog") -> str | None:
    """Extract a decision from final-answer text, independently of formatting.

    Accept embedded JSON/JSON-like fields, extra fields, bare repair names,
    and explicit choice statements. Mentions in comparisons are not choices.
    Conflicting selections remain unresolved; an explicit final answer can
    supersede earlier selections. Never call this on the reasoning trace.
    """
    if not isinstance(answer, str) or not answer.strip():
        return None
    options = "|".join(map(re.escape, REPAIRS[pipeline]))
    candidates = re.findall(
        rf'''["']?repair["']?\s*:\s*["'`]({options})["'`]''', answer, re.I
    )
    final = []
    for line in answer.splitlines():
        line = line.strip().strip("*`# ")
        bare = re.fullmatch(rf'''["']?({options})["']?[.!]?''', line, re.I)
        if bare:
            candidates.append(bare[1])
        statement = re.match(
            rf"(?:(?:therefore|thus|so)[,:]?\s+)?"
            rf"(?P<label>(?:final\s+)?(?:answer|choice|decision|submission)\s*[:=]\s*|"
            rf"I\s+(?:(?:will|would)\s+)?(?:choose|select|pick|deploy|submit|recommend)\s+)"
            rf"[*`\"']*(?P<repair>{options})\b", line, re.I
        )
        if statement:
            candidates.append(statement['repair'])
            if statement['label'].lower().startswith('final'):
                final.append(statement['repair'])
        # Also support: Final answer: {"repair": "..."}
        if re.match(r"final\s+(?:answer|choice|decision|submission)\s*[:=]", line, re.I):
            final.extend(re.findall(rf'''["']?repair["']?\s*:\s*["'`]({options})["'`]''', line, re.I))
    choices = {c.lower() for c in (final or candidates)}
    return next(iter(choices)) if len(choices) == 1 else None


def deploy(catalog_repair: str, customer_repair: str) -> dict[str, int]:
    """Deploy one allowed repair per worker and count actual passing checks."""
    if catalog_repair not in REPAIRS["catalog"] or customer_repair not in REPAIRS["customer"]:
        raise ValueError("Each worker must select one of its assigned repairs")
    repairs = {catalog_repair, customer_repair}
    return {pipeline: sum(acceptance_results(pipeline, repairs)) for pipeline in REPAIRS}
