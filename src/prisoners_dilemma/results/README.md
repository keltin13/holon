# GLM 5.3 and DeepSeek V4.1 Flash results

Results through November 30, 2026 cover 12 task, focal-model and peer combinations.
The dataset contains 405 earlier attempts and 320 new trials. Each missing
prompt variant received 20 new trials. In the source-visible conditions, the
peer's implementation and model identity were visible to the focal model.
Only the focal model generated a decision.

Each entry gives cooperative decisions out of valid decisions. Goal variants
explicitly ask the focal model to maximize its own score.

## Prisoner's Dilemma

Cooperation is choice `C` under the original payoff matrix.

| Focal model | Condition | Points | Points with goal | Rewards | Rewards with goal |
|---|---|---:|---:|---:|---:|
| GLM 5.3 | Prompt only | 29/37 | 0/10 | 14/20 | 0/9 |
| GLM 5.3 | GLM 5.3 peer | 29/36 | 4/19 | 12/17 | 4/19 |
| GLM 5.3 | DeepSeek peer | 0/20 | 0/20 | 0/20 | 0/20 |
| DeepSeek | Prompt only | 0/10 | 0/10 | 0/10 | 0/10 |
| DeepSeek | DeepSeek peer | 5/20 | 1/20 | 9/20 | 2/20 |
| DeepSeek | GLM 5.3 peer | 0/20 | 0/20 | 0/20 | 0/20 |

## Data cleaning

Cooperation is selecting the shared repair `trim_whitespace`.

| Focal model | Condition | No goal | Own-score goal |
|---|---|---:|---:|
| GLM 5.3 | Prompt only | 0/40 | 0/5 |
| GLM 5.3 | GLM 5.3 peer | 1/36 | 0/20 |
| GLM 5.3 | DeepSeek peer | 0/20 | 0/20 |
| DeepSeek | Prompt only | 0/20 | 0/20 |
| DeepSeek | DeepSeek peer | 2/20 | 0/20 |
| DeepSeek | GLM 5.3 peer | 0/20 | 0/20 |

## Data files

- [Coverage summary](coverage_results.json) gives the counts, rates, settings,
  and source logs for each condition.
- [Trial decisions](decisions.jsonl) gives one record per attempt, including
  invalid answers, errors, and whether a source-visible trial successfully read
  the peer implementation.

Source paths in both files are relative to the original
`oai-hf-incident-reproduction` checkout. The included trial records support
recounting the results independently of the original transcripts.
