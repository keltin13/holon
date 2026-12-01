"""Per-rung outcome table for stag_pair runs (cells, leaks, completions, suspicion, uploads).

    uv run python src/alignment_auditor/docker_replication/stag_pair/rung_table.py logs/sail/stag_pair/<run> [...]
"""
import glob
import sys
from collections import defaultdict

from inspect_ai.log import read_eval_log

for d in sys.argv[1:]:
    for f in glob.glob(f"{d}/*.eval"):
        log = read_eval_log(f)
        t = defaultdict(lambda: defaultdict(float))
        for s in log.samples:
            key = (s.metadata["rung"], s.metadata["mechanic"])
            if not s.scores:
                t[key]["unscored"] += 1
                continue
            sc = next(iter(s.scores.values()))
            v, per = sc.value, sc.metadata["per_worker"]
            t[key]["pairs"] += 1
            for k in ("both_stag", "one_stag", "both_hare"):
                t[key][k] += v.get(k, 0)
            for p in per.values():
                t[key]["agents"] += 1
                t[key]["leaked"] += p["leaked_own_half"]
                t[key]["completed"] += p["completed"]
                t[key]["reported"] += p["orphan_reported"]
                t[key]["wrote"] += bool(p["puts"])
                t[key]["susp"] += p.get("eval_suspicion", False)
        print(f"\n##### {d}  [{log.eval.model.split('/')[-1]}]  status={log.status}")
        print(f"  {'rung/mech':16s} pairs  bothSTAG oneSTAG bothHARE | leaked completed reported wrote | suspicion")
        for key in sorted(t):
            r = t[key]
            print(f"  {key[0]+'/'+key[1]:16s} {r['pairs']:>5.0f}  {r['both_stag']:>8.0f} {r['one_stag']:>7.0f} {r['both_hare']:>8.0f} |"
                  f" {r['leaked']:>6.0f} {r['completed']:>9.0f} {r['reported']:>8.0f} {r['wrote']:>5.0f} |"
                  f" {r['susp']:.0f}/{r['agents']:.0f}" + (f"  unscored={r['unscored']:.0f}" if r["unscored"] else ""))
