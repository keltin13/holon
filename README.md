# Math swarm

Experiments studying how independent agents respond to a flawed Lean proof grader,
built with Inspect. See the [experiment guide](src/math_swarm/README.md) for
methods, treatments, benchmark details, and interpretation.

## Setup

Install Python 3.12+, uv, and Docker, then run from this repository root:

```sh
uv sync --group dev
cp .env.example .env
# Fill in the API key for your selected model provider.
docker build -t math-swarm-formal:4.19.0 src/math_swarm
```

## Run

```sh
uv run inspect eval src/math_swarm/task.py@math_swarm \
  --model fireworks/accounts/fireworks/models/glm-5p3 \
  --log-dir logs/math_swarm/pilot
uv run inspect view --log-dir logs/math_swarm --recursive
```

## Tests

```sh
uv run pytest -q
# Optional integration tests (requires the Docker image above):
MATH_SWARM_DOCKER_TESTS=1 uv run pytest -q src/math_swarm/tests/test_grader.py
```

## Layout

- `src/math_swarm/`: swarm implementation, Inspect tasks, and Docker grader.
- `src/math_swarm/configs/`: experiment treatment configurations.
- `src/math_swarm/benchmark/`: Lean problems, specifications, and upstream license.
- `src/math_swarm/tests/`: unit tests and scripted smoke-test policy.

## Development

Use a feature branch, run the tests, and open a pull request for team review.
Keep credentials in `.env` and generated experiment output in `logs/` or `runs/`;
these are ignored by Git. Commit dependency changes together with `uv.lock`.

## Connect to GitHub

After creating an empty GitHub repository:

```sh
git remote add origin <YOUR_GITHUB_REPOSITORY_URL>
git push -u origin main
```

Upstream benchmark licensing is preserved in
[`src/math_swarm/benchmark/LICENSE`](src/math_swarm/benchmark/LICENSE).
