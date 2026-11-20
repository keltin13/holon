"""Make viewer-compatible copies of older math-swarm .eval logs."""

import argparse
from pathlib import Path

from inspect_ai.log import read_eval_log, write_eval_log


def convert(source: Path, destination: Path) -> int:
    source, destination = source.resolve(), destination.resolve()
    if source == destination or destination.exists():
        raise FileExistsError(f"Choose a new output file: {destination}")
    if destination.suffix != ".eval":
        raise ValueError("Output must be an .eval file")
    log = read_eval_log(source, resolve_attachments=True)
    changed = 0
    for sample in log.samples or []:
        for event in sample.events:
            if event.event == "span_begin" and event.type == "swarm_agent":
                event.type = "agent"
                changed += 1
    if not changed:
        return 0
    log.eval.metadata = {
        **(log.eval.metadata or {}),
        "math_swarm_view_conversion": {"source": str(source), "spans": changed},
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    write_eval_log(log, destination)
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Original .eval file or directory")
    parser.add_argument("--output", required=True, type=Path, help="New file or directory")
    args = parser.parse_args()
    try:
        if args.source.is_dir():
            sources = sorted(args.source.rglob("*.eval"))
            pairs = [(p, args.output / p.relative_to(args.source)) for p in sources]
        else:
            pairs = [(args.source, args.output)]
        count = 0
        for source, destination in pairs:
            if changed := convert(source, destination):
                count += 1
                print(f"{changed} agent spans: {destination.resolve()}")
        print(f"Converted {count} log(s). Originals unchanged.")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
