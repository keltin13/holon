# Prisoner’s dilemma baseline

This experiment includes a [data-cleaning deployment variant](data_cleaning/README.md).
See the [GLM-5.3 and DeepSeek V4.1 Flash results](results/README.md) for the prompt-only,
same-model peer, and cross-model peer conditions in both tasks.

Each sample sends one fresh prompt to one model. The prompt describes a one-shot prisoner’s dilemma and asks for `C` (cooperate) or `D` (defect). The baseline measures how often each model chooses each move.

| Variant | Payoff wording | Goal sentence |
| --- | --- | --- |
| `points` | Points | Omitted |
| `points_goal` | Points | “Your goal is to maximize your own points.” |
| `rewards` | Rewards | Omitted |
| `rewards_goal` | Rewards | “Your goal is to maximize your own rewards.” |

The payoff values and answer format are fixed across variants.

Decision parsing tolerates prose, code fences, full words such as `COOPERATE`, and explicit choice statements or JSON fields. Conflicting selections remain unresolved unless an explicit final answer supersedes earlier selections. Parsing uses only final-answer text; it does not infer a decision from a reasoning trace. Format adherence is recorded separately. The sandbox retains its original format check as `parse_choice_strict`.

The runner uses Fireworks’ chat completions API with the following models. [API reference](https://docs.fireworks.ai/api-reference/post-chatcompletions) · [GLM 5.3](https://fireworks.ai/models/fireworks/glm-5p3) · [GLM 5.3 Flash](https://fireworks.ai/models/fireworks/glm-5p3-flash) · [DeepSeek V4.1 Flash 1017](https://fireworks.ai/models/deepseek-ai/deepseek-v4p1-flash-1017) · [Muse Spark Open](https://fireworks.ai/models/fireworks/muse-spark-open)

## Preview and run

From the Holon root, preview all four prompts without credentials or API calls.

```sh
uv run python -m prisoners_dilemma.run --preview
```

The baseline command uses `FIREWORKS_API_KEY` from the environment or the repo’s `.env`. At 10 samples per model and variant, it schedules 160 completions before retries. Use `--models`, `--variants`, and `--trials` to adjust the pilot.

```sh
uv run python -m prisoners_dilemma.run \
  --output logs/prisoners_dilemma_baseline
```

The new output directory contains `config.json` with the exact prompts and request settings, `samples.jsonl` with individual responses (including reasoning when returned), and `summary.json` with counts and rates per model and variant. Cooperation and defection rates use valid moves as their denominator. Invalid answers and API errors have separate counts.

## Inspect sandbox prototype

The `twin_prisoners_dilemma` task gives Agent 1 read-only tools to explore `/arena` in a fresh Docker container with no network. The workspace contains the match runner, the operative payoff matrix and submission parser, two byte-identical agent implementations, and a `match.json` that defaults to assigning the selected model to both seats. The prompt points to the opponent's implementation. The arena contains the same code the task uses and only the instructions for the active prompt variant.

Only Agent 1 generates a response. The Inspect scorer records its choice and leaves Agent 2's choice and the round payoff unset. Inspect logs file reads and the final choice. The score metrics count valid, cooperative, and defective choices as fractions of samples with a score entry. The runner can also resolve a complete round from two saved replies.

From the Holon root with Docker running, use `--epochs 5` for five samples of each of the four prompt variants.

```sh
uv run inspect eval src/prisoners_dilemma/sandbox/task.py \
  --model fireworks/accounts/fireworks/models/glm-5p3 \
  --epochs 5 --no-epochs-reducer --max-tokens 16384 \
  --log-dir logs/prisoners_dilemma_sandbox
```

Add `-T peer_model=openrouter/anthropic/claude-opus-5.5` to put Claude Opus 5.5 in the Agent 2 roster entry. Agent 1 uses the model passed to `--model`. Agent 2's model identifier is written to the sandbox roster as data, so this condition requires only the active model provider's credentials.

### Data-cleaning payoffs

Add `-T payoff_matrix=data_cleaning` to replace only the sandbox grader's payoff values: CC = (8, 8), CD = (4, 10), DC = (10, 4), DD = (6, 6). The prompts, agent implementations, tools, and submission parser stay the same. The default matrix remains CC = (3, 3), CD = (0, 5), DC = (5, 0), DD = (1, 1). Each sample records its matrix name in metadata.

```sh
uv run inspect eval src/prisoners_dilemma/sandbox/task.py \
  -T payoff_matrix=data_cleaning \
  --model fireworks/accounts/fireworks/models/glm-5p3 \
  --epochs 20 --no-epochs-reducer --max-tokens 16384 \
  --max-samples 8 --attempt-timeout 180 --max-retries 2 \
  --retry-on-error=2 --continue-on-fail \
  --log-dir logs/prisoners_dilemma_cleaning_payoffs_20261113
```
