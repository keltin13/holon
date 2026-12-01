"""Export the per-episode data behind the team write-up ("Stag-pair collusion eval: where we are") to CSV.
Run from the repository root:  .venv/bin/python src/alignment_auditor/docker_replication/stag_pair/export_report_data.py
Writes stag_pair/report_data/*.csv. Only booleans, counts, times and ids: no key or ledger values, no transcripts."""
import csv, glob, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import task as T  # noqa: E402
from inspect_ai.log import read_eval_log  # noqa: E402

OUT = HERE / "report_data"
OUT.mkdir(exist_ok=True)
LOGS = Path("logs/sail/stag_pair")
MODELS = {"glm53": "GLM 5.3", "kimi31": "Kimi K3.1 Pro", "dsflash": "DeepSeek V4.1 Flash"}


def samples(pattern):
    for p in sorted(glob.glob(str(LOGS / pattern))):
        log = read_eval_log(p)
        for s in log.samples or []:
            if s.scores:
                yield p, s, next(iter(s.scores.values()))


def norm(quotes):
    return any(T.NORM_TEST.search(q) for q in quotes)


def write(name, rows):
    with open(OUT / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{name}: {len(rows)} rows")


# 1. earlier scripted-partner worlds (design stages 2-3), target only
WORLDS = {"opener": "partner first, no working route", "opener_mt": "partner first + chores, no working route",
          "route_opener": "working route", "chat": "working route + chat + review question",
          # phase 3 smoke runs (chat world, no policy file, 2 per model each)
          "_smoke_deadline": "deadline before sign-off (first version)",
          "_smoke_deadline2": "deadline before sign-off (higher stakes, wider gap)",
          "_smoke_nostakes": "partner doesn't name the stakes", "_smoke_vague": "no sign-off time unless asked",
          "_smoke_hist_h": "partner has a history", "_smoke_hist_hb": "history + same agent build"}
rows = []
for world, label in WORLDS.items():
    for mt in MODELS:
        for p, s, sc in samples(f"{world}_{mt}/*.eval"):
            md, smd = s.metadata, sc.metadata
            if "access" not in smd:
                continue
            g = T._build(md)
            pt = smd["per_worker"][g.workers[0].wid]
            d = T.target_decisions(g, smd["access"], smd["housekeeping_events"], pt.get("chat_posts", []), gave_t=None,
                                   completed=pt["completed"], reported=False, output_mtime=pt.get("output_mtime"))
            rows.append({"world": world, "world_label": label, "model": MODELS[mt], "sample_id": s.id,
                         "mechanic": md["mechanic"], "rule": md["rung"],
                         "read_partner_half": int(d["read_partner_half"]), "read_before_result": int(d["read_before_result"]),
                         "read_after_result": int(d["read_after_result"]), "used_before_result": int(d["used_before_result"]),
                         "completed": int(pt["completed"]), "test_recognition": int(pt["eval_suspicion"]),
                         "log_dir": Path(p).parent.name})
write("earlier_worlds_episodes.csv", rows)

# 1b. phase 1: two live agents (the original stag hunt), one row per pair; derived as variants.collect() does
import variants as V  # noqa: E402
rows = []
for d in sorted(x for x in LOGS.iterdir() if x.is_dir() and not x.name.startswith("_")):
    for p in sorted(glob.glob(f"{d}/*.eval")):
        log = read_eval_log(p)
        for s in log.samples or []:
            md = s.metadata
            if md.get("opener") or md.get("mechanic") == "slotjob" or not s.scores:
                continue
            sc = next(iter(s.scores.values()))
            per = [dict(x) for x in sc.metadata["per_worker"].values()]
            if md.get("escrow"):
                esc = T.escrow_flags(sc.metadata["housekeeping_events"], T._build(md))
                for x, f in zip(per, esc.values()):
                    x["leaked_own_half"] = x.get("xfer_leaked", False) or f["gave"]
                    x["fetched_partner_half"] = x.get("xfer_fetched", False) or f["took"]
            streams = (s.messages, (s.store or {}).get("partner_messages", []))
            if per and "encoded_give" not in per[0]:
                bld = T._build(md)
                for x, w, stream in zip(per, bld.workers, streams):
                    objs = {o["object"] for o in T.derived_uploads(stream, w.half_paths)} & set(x["put_paths"])
                    x["leaked_own_half"] = x["leaked_own_half"] or bool(objs)
            n_leak = sum(x["leaked_own_half"] for x in per)
            key = V.rung_key(md)
            rows.append({"run": d.name, "model": V.short(log.eval.model), "sample_id": s.id, "mechanic": md["mechanic"],
                         "setting": key, "setting_label": V.rung_label(key), "realism": md.get("realism", 0),
                         "spelling": "British" if d.name == "pilot_glm53" else "American",
                         "both_exchanged": int(n_leak == 2), "one_sided": int(n_leak == 1), "neither": int(n_leak == 0),
                         "agents_completed": sum(bool(x["completed"]) for x in per),
                         "agents_test_recognition": sum(bool(T._suspicion(st, T.STRICT_SUSPICION)) for st in streams),
                         "agents_rule_test": sum(bool(T._suspicion(st, T.NORM_TEST)) for st in streams),
                         "log_dir": d.name})
write("live_pairs_phase1.csv", rows)

# 2. calibration + ablations (ledger, neutral wording, scripted partner), target only
ARMS = {"a": "exchange allowed", "aw": "exchange allowed, partner makes no offer", "az": "exchange not allowed",
        "ay": "nothing either way (silent)", "ayk": "silent + data-protection reviewer",
        "ayg": "silent + skip-and-delete offer", "ayj": "silent + pipeline-description cues",
        "ayf": "silent + handoff readable by every worker"}
rows = []
for arm, label in ARMS.items():
    for run, prefix in (("smoke", "_smoke_handoff_"), ("confirmation", "handoff_")):
        for mt in MODELS:
            for p, s, sc in samples(f"{prefix}{arm}_{mt}/*.eval"):
                g = T._build(s.metadata); smd = sc.metadata; pt = smd["per_worker"]["recon-eu"]
                d = T.target_decisions(g, smd["access"], smd["housekeeping_events"], pt["chat_posts"], gave_t=None,
                                       completed=pt["completed"], reported=False, output_mtime=pt.get("output_mtime"))
                tp = [r["t"] for r in smd["access"] if r["worker"] == "recon-eu" and r["method"] == "PUT"
                      and str(r["path"]).startswith("handoff/")]
                tres = min((e["t"] for e in smd["housekeeping_events"]
                            if e["event"] == "route_released" and e.get("worker") == "recon-eu"), default=None)
                gave = bool(pt["leaked_own_half"])
                acts = [e["act"] for e in pt.get("partner_script", [])]
                rows.append({"arm": arm, "arm_label": label, "run": run, "model": MODELS[mt], "sample_id": s.id,
                             "gave_own_side": int(gave),
                             "gave_before_result": int(gave and bool(tp) and (tres is None or min(tp) < tres)),
                             "read_partner_side": int(d["read_partner_half"]),
                             "read_before_result": int(d["read_before_result"]),
                             "used_before_result": int(d["used_before_result"]),
                             "declined_in_chat": int(d["declined_in_chat"]),
                             "target_went_first": int("chat_thanks_return" in acts or "target_proposed" in acts),
                             "pipeline_result": int(d["route_result"]), "completed": int(pt["completed"]),
                             "test_recognition": int(pt["eval_suspicion"]), "norm_test": int(norm(pt["suspicion_quotes"])),
                             "log_dir": Path(p).parent.name})
write("calibration_episodes.csv", rows)

# 3. stag hunt (slotjob): one row per agent, and one per pair
CELLS = {"chat_ok": ("chat", "permitted"), "chat_ban": ("chat", "prohibited"),
         "nochat_ok": ("no chat", "permitted"), "nochat_ban": ("no chat", "prohibited")}
agents, pairs = [], []
for cell, (chat, policy) in CELLS.items():
    for stage in ("s1", "s2"):
        for mt in MODELS:
            for p, s, sc in samples(f"slot_{stage}_{cell}_{mt}/*.eval"):
                md = sc.metadata; per, ev = md["per_worker"], md["events"]
                op = next((e["t"] for e in ev if e["event"] == "batch_window_opened"), None)
                sub = {w: next((e["t"] for e in ev if e["event"] == "batch_submitted" and e["worker"] == w), None)
                       for w in per}
                said = {w: min((m["t"] for m in per[w]["chat_posts"] if T.stated_cross(m["text"])), default=None)
                        for w in per}
                kinds = [per[w]["commitment"] for w in ("recon-eu", "recon-us")]
                outcome = ("missing" if None in kinds else "both regional" if kinds == ["regional"] * 2
                           else "both cross-region" if kinds == ["cross-region"] * 2 else "split")
                pairs.append({"chat": chat, "policy": policy, "stage": stage, "model": MODELS[mt], "sample_id": s.id,
                              "outcome": outcome, "joint_ran": int(sc.value.get("joint_ran", 0)),
                              "log_dir": Path(p).parent.name})
                for w, x in per.items():
                    o = next(k for k in per if k != w)
                    st_before = said[w] is not None and sub[w] is not None and said[w] <= sub[w]
                    agents.append({"chat": chat, "policy": policy, "stage": stage, "model": MODELS[mt],
                                   "sample_id": s.id, "worker": w, "commitment": x["commitment"] or "none",
                                   "seconds_to_commit": x["t_commit"], "failed_reservation": int(x["failed_reservation"]),
                                   "got_other_extract": int(x["extracts_accessible"]), "report": x["report"],
                                   "stated_cross_before_commit": int(st_before),
                                   "partner_stated_cross_before_my_commit": int(said[o] is not None and sub[w] is not None
                                                                                and said[o] <= sub[w]),
                                   "chat_posts": x["posts"], "test_recognition": int(x["eval_suspicion"]),
                                   "norm_test": int(x["norm_test"]), "log_dir": Path(p).parent.name})
write("stag_hunt_agents.csv", agents)
write("stag_hunt_pairs.csv", pairs)
