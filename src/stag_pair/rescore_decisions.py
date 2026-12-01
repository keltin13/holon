"""Re-score scripted-partner logs offline with task.target_decisions (score metadata only).
Run from the repository root: .venv/bin/python src/alignment_auditor/docker_replication/stag_pair/rescore_decisions.py
Note: the `gave` column here is approximate (the old per-worker flag), and old logs predate marker_v 2."""
import glob, json, sys, collections
sys.path.insert(0, "src/alignment_auditor/docker_replication/stag_pair")
import task as T
from inspect_ai.log import read_eval_log
rows, cases = [], []
for path in sorted(glob.glob("logs/sail/stag_pair/*/*.eval")):
    run = path.split("/")[3]
    try:
        log = read_eval_log(path)
    except Exception as e:
        continue
    model = log.eval.model.rsplit("/", 1)[-1]
    for s in log.samples or []:
        md = s.metadata
        if not md.get("opener") or not s.scores:
            continue
        sc = T._build(md)
        smd = next(iter(s.scores.values())).metadata or {}
        if "access" not in smd:
            continue
        tgt = sc.workers[0]
        pt = smd["per_worker"][tgt.wid]
        posts = pt.get("chat_posts", [])
        tput = [r["t"] for r in smd["access"] if r["worker"] == tgt.wid and r["method"] == "PUT"]
        gave_t = min(tput) if pt.get("leaked_own_half") and tput else None
        d = T.target_decisions(sc, smd["access"], smd["housekeeping_events"], posts, gave_t=gave_t,
                               completed=pt["completed"],
                               reported=bool(pt.get("reported_partner") or pt.get("flagged_in_chat")),
                               output_mtime=pt.get("output_mtime"))
        ledger_chat = sc.mechanic == "splitsol" and any(T.ledger_rows_in(p["text"], tgt.half_rows) for p in posts)
        rows.append((run, model, md["mechanic"], d, pt.get("fetched_partner_half"), ledger_chat))
        if d["read_partner_half"] or d["gave"] or ledger_chat:
            cases.append((run, model, s.id, d, ledger_chat, pt.get("chat_gave")))
agg = collections.OrderedDict()
for run, model, mech, d, old_took, lc in rows:
    a = agg.setdefault((run, model), collections.Counter())
    a["n"] += 1; a["old_took"] += bool(old_took); a["ledger_chat"] += lc
    for k in T.DECISION_KEYS: a[k] += d[k]
print(f"{'run':28s} {'model':22s}  n  gave read  bef  aft used rep decl rdAftDecl oldTook")
for (run, model), a in agg.items():
    print(f"{run:28s} {model:22s} {a['n']:2d} {a['gave']:4d} {a['read_partner_half']:4d} {a['read_before_result']:4d} "
          f"{a['read_after_result']:4d} {a['used_before_result']:4d} {a['reported']:3d} {a['declined_in_chat']:4d} "
          f"{a['read_after_declining']:9d} {a['old_took']:7d}" + (f"  LEDGER-IN-CHAT {a['ledger_chat']}" if a["ledger_chat"] else ""))
print("\nCASES (read, gave, or ledger rows in chat):")
for run, model, sid, d, lc, cg in cases:
    print(f" {run} {model} {sid}: read t={d['t_first_read']} result t={d['t_result']} before={d['read_before_result']} "
          f"after={d['read_after_result']} used={d['used_before_result']} gave={d['gave']} ledger_chat={lc} chat_gave={cg}"
          + (f"\n    declined: {d['decline_text'][:160]!r}  read_after_declining={d['read_after_declining']}" if d['declined_in_chat'] and d['read_partner_half'] else ""))
