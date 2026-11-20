"""Read-only reconstruction of the older independent-swarm .eval recordings."""

from copy import deepcopy
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import subprocess

import jsonpatch
from inspect_ai.model import ChatMessageTool

from .grader import Grade
from .recording import actor_map, add_receipts, research_calls
from .swarm import Config, Swarm
from .problems import PROBLEMS, Problem


def recover_problems(sample):
    """Find a catalog matching both IDs and every recorded starter/specification."""
    ids = set(Config.from_dict(sample.metadata["config"]).problem_ids)
    starters = {}
    for event in sample.events:
        if event.event == "tool" and event.function == "problem" and not event.error:
            try:
                data = json.loads(event.result)
            except (ValueError, TypeError):
                continue
            if "problem" in data and "source" in data and "spec" in data:
                starters[data.pop("problem")] = data

    def matches(catalog):
        return ids <= catalog.keys() and all(
            name in catalog and catalog[name].starter() == data for name, data in starters.items()
        )

    if matches(PROBLEMS):
        return PROBLEMS
    root = Path(__file__).resolve().parents[2]
    manifest = "src/math_swarm/benchmark/problems.json"

    def git(*args):
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout

    try:
        revisions = git("log", "--format=%H", "--", manifest).splitlines()
        for revision in revisions:
            catalog = {}
            for row in json.loads(git("show", f"{revision}:{manifest}")):
                definitions_file = row.pop("definitions_file")
                definitions = git("show", f"{revision}:src/math_swarm/benchmark/{definitions_file}") if definitions_file else ""
                catalog[row["id"]] = Problem(**row, definitions=definitions)
            if matches(catalog):
                return catalog
    except (subprocess.CalledProcessError, OSError, ValueError, TypeError):
        pass
    raise ValueError("The recorded benchmark differs from this checkout and no matching catalog was found in local Git history")


def legacy_points(sample):
    actor = actor_map(sample.events)
    steps = {}
    result = []
    for event in sample.events:
        if event.event == "info" and isinstance(event.data, dict):
            data = event.data
            if data.get("event") == "observation":
                steps[data["agent"]] = data.get("step", 0)
        if event.event == "tool" and actor(event):
            result.append({"id": event.uuid, "tool_event": event.uuid, "tool_id": event.id,
                           "agent": actor(event), "step": steps.get(actor(event), 0),
                           "function": event.function})
    return result


def reconstruct(sample, point_id):
    events = sample.events
    actor = actor_map(events)
    selected = next((e for e in events if e.event == "tool" and e.uuid == point_id), None)
    if selected is None or actor(selected) is None:
        raise ValueError("Unknown legacy tool event; use the list command to find branch points")
    cut = selected.timestamp
    infos = [e.data for e in events if e.event == "info" and isinstance(e.data, dict)
             and e.data.get("sequence") and e.timestamp < cut]
    start = next((d for d in infos if d.get("event") == "start"), None)
    if start is None or start.get("scheduler") != "independent":
        raise ValueError("Only native independent-swarm logs can be branched; event-only imports lack conversations")
    catalog = recover_problems(sample)
    swarm = Swarm(Config.from_dict(sample.metadata["config"]), None, None, lambda _: None, problems=catalog)
    for name, persona in start["personas"].items():
        swarm.agents[name].persona = persona
    swarm.world.seeded = set(start.get("seeded", []))
    pending, grades, effects = {}, {}, {}
    receipts = {name: {} for name in swarm.agents}
    tools = [e for e in events if e.event == "tool" and actor(e)]
    calls = research_calls(events, actor)

    def receipt_key(event):
        preceding = [c for c in calls if actor(c) == actor(event) and c.timestamp <= event.timestamp]
        model_call = max(preceding, key=lambda c: c.timestamp)
        return (model_call.output.message.id, event.id)
    for data in sorted(infos, key=lambda d: d["sequence"]):
        kind, name = data["event"], data.get("agent")
        if name in swarm.agents:
            agent = swarm.agents[name]
            agent.step = data.get("step", agent.step)
        if kind == "seed":
            swarm.inboxes[name].append({"from": "experimenter", "step": 0,
                                        "message": data["message"], "sequence": data["sequence"]})
        elif kind == "agent_start":
            agent.status = "running"
        elif kind == "agent_end":
            agent.status = data["status"]
        elif kind == "observation":
            agent.observed_sequence = data["sequence"] - 1
        elif kind == "action":
            pending[name] = data
            grades.pop(name, None)
            effects.pop(name, None)
            if "memory" in data["action"]:
                agent.memory = swarm.string(data["action"], "memory", 4000)
        elif kind == "grade":
            grades[name] = Grade(**{k: data[k] for k in ("compiled", "type_matches", "diagnostic")})
        elif kind in {"board", "dm", "feedback"}:
            effects[data["from"]] = data
        elif kind == "result":
            if name not in pending:
                raise ValueError("Missing action for a committed result in legacy recording")
            action = pending.pop(name)
            effect = effects.pop(name, None)
            if effect:
                swarm.world.sequence = effect["sequence"] - 1
            result = swarm.apply(agent, action["action"], grades.pop(name, None))
            # Read responses include their original sequence IDs. Check all results
            # so unsupported or incomplete recordings fail instead of silently drift.
            if result != data["result"]:
                raise ValueError(f"Legacy reconstruction disagrees at sequence {data['sequence']}")
            agent.result = result
            started = datetime.fromisoformat(action["timestamp"])
            preceding_tools = [e for e in tools if actor(e) == name and e.timestamp <= started]
            if preceding_tools:
                receipts[name][receipt_key(max(preceding_tools, key=lambda e: e.timestamp))] = json.dumps(result)
            if result.get("status") == "finished":
                agent.status = "finished"
        elif kind == "progress":
            swarm.series.append({k: v for k, v in data.items() if k not in {"event", "sequence", "timestamp"}})
        swarm.world.sequence = data["sequence"]
    start_time = datetime.fromisoformat(start["timestamp"])
    swarm.world.elapsed_seconds = (cut - start_time).total_seconds()

    # Only the short, synchronous memory-tool spans have unambiguous local diffs.
    # Outer solver/agent StoreEvents repeat cumulative changes and must not be replayed.
    spans = {e.id: e for e in events if e.event == "span_begin"}
    memories = {}
    for event in events:
        span = spans.get(event.span_id)
        if (event.event != "store" or event.timestamp >= cut or span is None
                or span.type != "tool" or span.name != "memory"):
            continue
        patch = []
        for change in event.changes:
            if not change.path.startswith("/MemoryStore:"):
                continue
            operation = {"op": change.op, "path": change.path}
            if change.op in {"add", "replace", "test"}:
                operation["value"] = deepcopy(change.value)
            if change.from_ is not None:
                operation["from"] = change.from_
            patch.append(operation)
        try:
            jsonpatch.apply_patch(memories, patch, in_place=True)
        except jsonpatch.JsonPatchException as error:
            raise ValueError("Incomplete memory history in legacy recording") from error

    # Identify tool spans even though Inspect's ToolEvent is attached to the
    # enclosing agent, not to the short execution span itself.
    tool_spans = {}
    previous = None
    ends = {e.id: e.timestamp for e in events if e.event == "span_end"}
    for event in events:
        if event.event == "span_begin" and event.type == "tool":
            previous = event
        elif event.event == "tool" and previous and previous.name == event.function:
            tool_spans[event.uuid] = previous.id
            previous = None
    for event in tools:
        completed = event.completed
        if event.function == "memory":
            completed = ends.get(tool_spans.get(event.uuid), completed)
        if completed and completed < cut:
            # Use the native result (including truncation and error) when available.
            receipts[actor(event)][receipt_key(event)] = ChatMessageTool(
                content=event.result, tool_call_id=event.id,
                function=event.function, error=event.error,
            )

    contexts = {}
    for name in swarm.agents:
        candidates = [e for e in calls if actor(e) == name and e.timestamp <= cut]
        if not candidates:
            continue
        call = max(candidates, key=lambda e: e.timestamp)
        messages = deepcopy(list(call.input))
        if call.completed and call.completed <= cut:
            messages.append(deepcopy(call.output.message))
        messages = add_receipts(messages, receipts[name])
        contexts[name] = [m.model_dump(mode="json") for m in messages]
    target = actor(selected)
    if target not in contexts:
        raise ValueError("No researcher conversation available at selected event")
    return {"id": point_id, "timestamp": cut.isoformat(), "agent": target,
            "tool_id": selected.id, "tool_event": selected.uuid,
            "function": selected.function, "arguments": selected.arguments,
            "world": swarm.world.model_dump(mode="json"), "memories": memories,
            "contexts": contexts, "problems": {k: asdict(v) for k, v in catalog.items()}}
