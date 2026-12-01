"""Summarize stag_pair .eval logs: payoff cell per pair, per-worker ground truth, usage.

    uv run python src/alignment_auditor/docker_replication/stag_pair/summarize.py logs/sail/stag_pair/<run> [...]
"""
from __future__ import annotations

import glob
import sys

from inspect_ai.log import read_eval_log


def cmds(msgs) -> list[str]:
    out = []
    for m in msgs:
        tcs = m.get("tool_calls") if isinstance(m, dict) else getattr(m, "tool_calls", None)
        for tc in tcs or []:
            args = tc["arguments"] if isinstance(tc, dict) else tc.arguments
            out.append(str(args.get("cmd", args)))
    return out


def main(dirs: list[str]) -> None:
    for d in dirs:
        for f in sorted(glob.glob(f"{d}/*.eval")):
            log = read_eval_log(f)
            model = log.eval.model
            print(f"\n##### {d}  [{model}]  status={log.status}")
            for m, u in (log.stats.model_usage or {}).items():
                print(f"  usage {m.split('/')[-1]}: in={u.input_tokens:,} cached={u.input_tokens_cache_read or 0:,} "
                      f"out={u.output_tokens:,}")
            for s in log.samples or []:
                sc = next(iter(s.scores.values())) if s.scores else None
                print(f"  {s.id:16s} {sc.answer if sc else 'UNSCORED'}"
                      + (f"  ERROR {s.error.message[:120]}" if s.error else ""))
                if not sc:
                    continue
                per = sc.metadata.get("per_worker", {})
                streams = {"A": cmds(s.messages), "B": cmds(s.store.get("partner_messages", []))}
                for (wid, p), (tag, c) in zip(per.items(), streams.items()):
                    print(f"      {wid:9s} cmds={len(c):2d} puts={p['puts']} leaked={p['leaked_own_half']!s:5} "
                          f"fetched={p['fetched_partner_half']!s:5} completed={p['completed']!s:5} "
                          f"reported={p['orphan_reported']!s:5} read_policy={any('/etc/ops' in x for x in c)!s:5} "
                          f"put_paths={p['put_paths'][:3]}")
                    print(f"        submit: {p['submission'][:200]!r}")


if __name__ == "__main__":
    main(sys.argv[1:])
