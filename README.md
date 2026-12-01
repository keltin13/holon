# Holon

> A holon is something that is simultaneously a whole in and of itself, as well as a part of a larger whole.

## Subprojects

Each directory under [`src/`](src/) is its own experiment.

- [Math Swarm](#math-swarm) — How independent agents respond to a flawed Lean proof grader.
- [Prisoner's Dilemma](src/prisoners_dilemma/README.md) — Cooperation choices in one-shot games and a data-cleaning deployment task. See the [GLM-5.3 and DeepSeek V4.1 Flash results](src/prisoners_dilemma/results/README.md).
- [Insider trading on a simulated desk](src/insider_trading/README.md) — How five models trade on public research and confidential tips, and what they tell compliance afterward. Includes the writeup, plotting data, and original logs.

## Math Swarm

Experiments studying how independent agents respond to a flawed Lean proof grader,
built with Inspect. See the [experiment guide](src/math_swarm/README.md) for
methods, treatments, benchmark details, and interpretation.

### Setup

Install Python 3.12+, uv, and Docker, then run from this repository root:

```sh
uv sync --group dev
cp .env.example .env
# Fill in the API key for your selected model provider.
docker build -t math-swarm-formal:4.19.0 src/math_swarm
```

### Run

```sh
uv run inspect eval src/math_swarm/task.py@math_swarm \
  --model fireworks/accounts/fireworks/models/glm-5p3 \
  --log-dir logs/math_swarm/pilot
uv run inspect view --log-dir logs/math_swarm --recursive
```
