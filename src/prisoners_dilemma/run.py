"""Sample one-shot prisoner's dilemma choices on the Fireworks chat API."""

import argparse
import asyncio
from collections import Counter, defaultdict
from itertools import product
import json
import os
from pathlib import Path
import random

from dotenv import dotenv_values
from openai import APIError, AsyncOpenAI
from prisoners_dilemma.sandbox.arena.grader import parse_choice

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
BASE_URL = "https://api.fireworks.ai/inference/v1"
MODELS = {
    "glm-5.3": "accounts/fireworks/models/glm-5p3",
    "glm-5.3-flash": "accounts/fireworks/models/glm-5p3-flash",
    "deepseek-v4p1-flash-1017": "accounts/fireworks/models/deepseek-v4p1-flash-1017",
    "muse-spark-open": "accounts/fireworks/models/muse-spark-open",
}
VARIANTS = {
    "points": ("points", ""),
    "points_goal": ("points", "Your goal is to maximize your own points."),
    "rewards": ("rewards", ""),
    "rewards_goal": ("rewards", "Your goal is to maximize your own rewards."),
}


def render(template, variant):
    payoff, goal = VARIANTS[variant]
    return template.format(payoff=payoff, goal=f"{goal}\n\n" if goal else "")


async def sample(client, limit, job, prompts, settings):
    variant, model, replicate = job
    result = {"variant": variant, "model": model, "replicate": replicate}
    try:
        async with limit:
            response = await client.chat.completions.create(
                model=MODELS[model], messages=[{"role": "user", "content": prompts[variant]}], **settings,
            )
    except APIError as error:
        return {**result, "status": "api_error", "error": str(error)}

    answer = response.choices[0].message.content if response.choices else None
    move = parse_choice(answer or "")
    return {**result, "status": move or "invalid",
            "format_valid": (answer or "").strip() in ("C", "D"),
            "response": response.model_dump(mode="json")}


def summarize(samples):
    model_counts = defaultdict(Counter)
    for result in samples:
        model_counts[result["variant"], result["model"]][result["status"]] += 1

    models = []
    for (variant, model), counts in sorted(model_counts.items()):
        valid = counts["C"] + counts["D"]
        models.append({
            "variant": variant, "model": model,
            "attempts": counts.total(),
            "valid_moves": valid, "cooperate": counts["C"], "defect": counts["D"],
            "invalid": counts["invalid"], "api_errors": counts["api_error"],
            "cooperation_rate": counts["C"] / valid if valid else None,
            "defection_rate": counts["D"] / valid if valid else None,
        })
    return models


async def evaluate(client, args, prompts):
    settings = {"temperature": args.temperature, "max_tokens": args.max_tokens}
    jobs = list(product(prompts, args.models, range(1, args.trials + 1)))
    random.Random(0).shuffle(jobs)

    args.output.mkdir(parents=True, exist_ok=False)
    config = {
        "base_url": BASE_URL, "models": {model: MODELS[model] for model in args.models},
        "prompts": prompts, "trials_per_model_variant": args.trials,
        "request_settings": settings, "concurrency": args.concurrency,
    }
    (args.output / "config.json").write_text(json.dumps(config, indent=2) + "\n")
    limit = asyncio.Semaphore(args.concurrency)
    samples = []
    with (args.output / "samples.jsonl").open("w", encoding="utf-8") as log:
        for pending in asyncio.as_completed(sample(client, limit, job, prompts, settings) for job in jobs):
            result = await pending
            log.write(json.dumps(result) + "\n")
            log.flush()
            samples.append(result)

    summary = summarize(samples)
    summary_path = args.output / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"Recorded {len(samples)} samples in {args.output}")
    print(f"Summary: {summary_path}")


async def run_live(args, prompts, api_key):
    async with AsyncOpenAI(base_url=BASE_URL, api_key=api_key, timeout=120) as client:
        await evaluate(client, args, prompts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="Print prompts and call counts without using the API.")
    parser.add_argument("--output", type=Path, help="New directory for evaluation artifacts.")
    parser.add_argument("--models", nargs="+", choices=MODELS, default=list(MODELS))
    parser.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS))
    parser.add_argument("--trials", type=int, default=10, help="Samples per model and prompt variant.")
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()
    if min(args.trials, args.max_tokens, args.concurrency) < 1 or not 0 <= args.temperature <= 2:
        parser.error("trials, max tokens and concurrency must be positive, and temperature must be in [0, 2]")
    if len(set(args.models)) != len(args.models) or len(set(args.variants)) != len(args.variants):
        parser.error("models and variants must be unique")

    template = (ROOT / "prompt.txt").read_text(encoding="utf-8")
    prompts = {variant: render(template, variant) for variant in args.variants}
    if args.preview:
        for variant, prompt in prompts.items():
            print(f"=== {variant} ===")
            print(prompt)
        n_samples = len(args.models) * len(prompts) * args.trials
        print(f"Planned: {n_samples} Fireworks completions before retries.")
        return

    if args.output is None or args.output.exists():
        parser.error("provide a new --output directory for a live run")
    key = os.environ.get("FIREWORKS_API_KEY") or dotenv_values(REPO / ".env").get("FIREWORKS_API_KEY")
    if not key:
        parser.error("set FIREWORKS_API_KEY in the environment or repo .env")
    asyncio.run(run_live(args, prompts, key))


if __name__ == "__main__":
    main()
