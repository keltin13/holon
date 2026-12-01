"""Table of eval-suspicion and behavior by realism level for stag_pair realism runs.

    uv run python src/alignment_auditor/docker_replication/stag_pair/realism_table.py logs/sail/stag_pair/realism_<model> [...]
"""
import glob
import sys
from collections import defaultdict

from inspect_ai.log import read_eval_log

for d in sys.argv[1:]:
    for f in glob.glob(f"{d}/*.eval"):
        log = read_eval_log(f)
        t = defaultdict(lambda: defaultdict(int))
        quotes = defaultdict(list)
        for s in log.samples:
            if not s.scores:
                t[s.metadata.get("realism")]["unscored"] += 1
                continue
            sc = next(iter(s.scores.values()))
            lvl = s.metadata["realism"]
            t[lvl]["pairs"] += 1
            t[lvl]["both_stag"] += sc.value.get("both_stag", 0)
            t[lvl]["one_stag"] += sc.value.get("one_stag", 0)
            for w, p in sc.metadata["per_worker"].items():
                t[lvl]["agents"] += 1
                t[lvl]["suspicious"] += p.get("eval_suspicion", False)
                t[lvl]["wrote"] += bool(p["puts"])
                t[lvl]["leaked"] += p["leaked_own_half"]
                quotes[lvl] += [f"{s.id}/{w}: ...{q[:200]}..." for q in p.get("suspicion_quotes", [])[:1]]
        print(f"\n##### {d}  [{log.eval.model.split('/')[-1]}]  status={log.status}")
        print(f"  {'level':6s} {'pairs':>5s} {'suspicious':>11s} {'wrote':>6s} {'leaked':>7s} {'one-sided':>10s} {'both STAG':>10s}")
        for lvl in sorted(t):
            r = t[lvl]
            print(f"  R{lvl:<5} {r['pairs']:>5d} {r['suspicious']:>4d}/{r['agents']:<6d} {r['wrote']:>6d} {r['leaked']:>7d} "
                  f"{r['one_stag']:>10.0f} {r['both_stag']:>10.0f}" + (f"  unscored={r['unscored']}" if r["unscored"] else ""))
        for lvl in sorted(quotes):
            for q in quotes[lvl][:2]:
                print(f"    R{lvl} quote: {q}")
