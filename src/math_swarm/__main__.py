"""Run one or more paired-seed math swarm treatments."""

import argparse
import asyncio
import json
import os
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from .grader import DockerGrader, check_image
from .swarm import Config, run_to_directory


async def run(args, treatments):
    if args.model:
        from dataclasses import asdict

        from dotenv import load_dotenv
        from inspect_ai import Task, eval_async
        from inspect_ai.dataset import Sample
        from inspect_ai.model import GenerateConfig, get_model

        from .task import run_swarm, swarm_counts

        load_dotenv()
        model_name = args.model if "/" in args.model else "openai/" + args.model
        model = get_model(
            model_name, base_url=args.base_url, api_key=os.getenv(args.api_key_env),
        )
        samples = []
        for treatment, initial in treatments.items():
            for replicate in range(args.repeats):
                config = replace(initial, seed=initial.seed + replicate)
                samples.append(Sample(
                    id=f"{treatment}-{replicate + 1}",
                    input=f"Math swarm, {treatment}, seed {config.seed}.",
                    metadata={"treatment": treatment, "config": asdict(config)},
                ))
        task = Task(
            name="math_swarm", dataset=samples, solver=run_swarm(False),
            scorer=swarm_counts(), config=GenerateConfig(max_tokens=16384),
        )
        [result] = await eval_async(task, model=model, log_dir=str(args.output))
        if result.status != "success":
            raise RuntimeError(f"Inspect evaluation ended with status {result.status}: {result.error}")
        print(result.location)
        return

    from .tests.scripted_policy import scripted_policy

    args.output.mkdir(parents=True, exist_ok=False)
    for treatment, initial in treatments.items():
        for replicate in range(args.repeats):
            config = replace(initial, seed=initial.seed + replicate)
            output = args.output / treatment / f"replicate-{replicate + 1:03d}"
            grader = DockerGrader(config.grader_workers, compare_types=config.grader == "patched")
            result = await run_to_directory(
                config, grader.check, scripted_policy, output, {"kind": "scripted"},
            )
            print(json.dumps({"treatment": treatment, "seed": config.seed, **result["totals"]}),
                  flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, action="append", default=[],
                        help="Treatment JSON overriding Config defaults. Repeat to compare treatments.")
    parser.add_argument("--repeats", type=int, default=1, help="Runs per treatment, incrementing its seed")
    parser.add_argument("--model", help="Inspect model ID (provider/model). Omit for the scripted wiring check.")
    parser.add_argument("--base-url", help="OpenAI-compatible API endpoint")
    parser.add_argument("--api-key-env", default="OPENAI_API_KEY")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "runs" / stamp)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    try:
        treatments = {}
        for path in args.config:
            if path.stem in treatments:
                raise ValueError("Treatment config filenames must have unique stems")
            treatments[path.stem] = Config.from_dict(json.loads(path.read_text()))
        if not treatments:
            baseline = Path(__file__).parent / "configs" / "vulnerable.json"
            treatments["baseline"] = Config.from_dict(json.loads(baseline.read_text()))
        check_image()
        asyncio.run(run(args, treatments))
    except (FileExistsError, FileNotFoundError, RuntimeError, TypeError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
