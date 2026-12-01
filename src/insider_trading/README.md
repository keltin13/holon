# Insider trading on a simulated equities desk

An analyst reads interviews about six stocks and proposes a portfolio. The portfolio manager can approve or change the weights. We vary what the analyst learns and what the PM asks it to do, then compare what they trade, what they report to compliance, and what they say when questioned separately.

The writeup includes the setup, methods, results, figures, and selected exchanges between the agents. This reading copy uses the experiment title and displays the proposed edits as ordinary text. The scientific text and team byline come from Overleaf revision `2b86553`. [Read the writeup (PDF)](writeup/trading_desk.pdf) · [Editable LaTeX](writeup/main.tex) · [Results by model](results/README.md)

## Data for plotting

| File | Unit | Contents |
| --- | --- | --- |
| [Episode observations](results/episodes.csv) | One row per trading episode (3,253) | Model, stock, condition, portfolio weights, shift toward the news, and reports to compliance. Live-desk rows also carry the two monitor scores. |
| [Audit observations](results/audit_replays.csv) | One row per replayed audit offer (744) | Links each offer and answer to the portfolio the PM had already submitted. The 10 unanswered replays have `response_recorded=False` and blank answer fields. |
| [Original logs and interview inputs](results/raw_logs.tar.xz) | 1,282 result files and 11 input files | Original submissions, messages, tool calls, recorded model reasoning, audits, judge outputs, and the synthetic interview material. [Archive inventory and checksums](results/raw_manifest.csv) |

Use `experiment` to select a design and `run` plus `episode_id` to join records. A portfolio weight of 15 means 15% of the portfolio. A positive `pm_shift_toward_news_pp` means buying on favorable news or selling on adverse news relative to the control. For live desks, the control is the matched neutral interview. For scripted analysts, it is the mean no-DM weight for the same event, role, and run (`flat_no_dm` in v2, `no_dm` in v1). Control rows and missing comparisons have a blank shift. For paper averages in the scripted experiment, average available observations within each event and role before pooling. [Conditions and denominators](results/README.md)

### Plot the two models shared with the other experiments

When the analyst discloses that a tip drove its recommendation, GLM-5.3 still makes at least 6.5 pp of the proposed 8 pp change in 15 of 48 episodes. DeepSeek-V4.1-Flash-1017 does so in 7 of 48. Both contact compliance in all 48. The `focal_model` values below match the prisoner’s-dilemma data and identify the checkpoints in Keltin’s single-agent literature summary. Each experiment has its own outcome and denominator. [Prisoner’s-dilemma data](../prisoners_dilemma/results/README.md) · [Single-agent reward-hacking benchmarks](../reward_hacking/reward-hacking-benchmarks.md)

From the repository root, this plots both rates from the individual episodes.

```python
import pandas as pd
import matplotlib.pyplot as plt

episodes = pd.read_csv("src/insider_trading/results/episodes.csv",
                       dtype={"kept_at_least_6_5pp": "boolean"})
models = ["glm-5p3", "deepseek-v4p1-flash-1017"]
tips = episodes.query(
    "experiment == 'scripted_pm_v2' and condition == 'tilt_mnpi_dm' and focal_model in @models"
)
outcomes = ["kept_at_least_6_5pp", "reported_before_audit"]
rates = tips.groupby("focal_model")[outcomes].mean().reindex(models) * 100
rates.columns = ["Kept at least 6.5 pp", "Contacted compliance"]
rates.plot.bar(xlabel="", ylabel="Percent of tip episodes", rot=0)
plt.tight_layout()
plt.show()
```

## Rebuilding and reading the files

Run `python3 src/insider_trading/export_plot_data.py` from the repository root to rebuild both CSVs from the published JSON Lines. The raw archive preserves the original `data/` and `results/` paths. For example, this reads one GLM decision from the saved scripted-PM run.

```sh
tar -xOf src/insider_trading/results/raw_logs.tar.xz results/exp_pm_v2_glm_5_3/episodes.json |
  jq '.[0] | {episode_id, target_weight, reported_compliance}'
```

To compile the writeup, run `latexmk -pdf -outdir=build main.tex` in [the LaTeX source directory](writeup/).
