"""List, export, edit, and resume post-hoc swarm branches without timing replay."""

import argparse
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json
from pathlib import Path

from pydantic import TypeAdapter
from inspect_ai.log import read_eval_log
from inspect_ai.model import ChatMessage, ChatMessageTool, ContentText
from inspect_ai.tool import ToolCall, ToolCallError
from inspect_ai.util import Store

from .problems import PROBLEMS, Problem
from .swarm import Config, Swarm, World

MESSAGES = TypeAdapter(list[ChatMessage])


def benchmark_digest(data=None):
    data = data if data is not None else {name: asdict(problem) for name, problem in PROBLEMS.items()}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def select_sample(log, sample_id, epoch=1):
    samples = [s for s in log.samples or [] if str(s.id) == str(sample_id) and s.epoch == epoch]
    if len(samples) != 1:
        raise ValueError(f"Expected one sample {sample_id!r}, epoch {epoch}; found {len(samples)}")
    return samples[0]


def points(sample):
    archive = sample.metadata.get("swarm_checkpoints")
    if archive is not None:
        if archive.get("version") != 1:
            raise ValueError("Unsupported checkpoint archive version")
        return [{k: p[k] for k in ("id", "agent", "step", "function", "tool_id", "tool_event")}
                for p in archive["points"]]
    from .legacy import legacy_points
    return legacy_points(sample)


def insert_tool_results(messages, results, *, cancel_missing=False, keep_pending=None):
    """Rebuild tool-result batches in call order, retaining completed effects."""
    added = {r.tool_call_id: r for r in results}
    output = []
    index = 0
    while index < len(messages):
        message = messages[index]
        index += 1
        output.append(message)
        if message.role != "assistant" or not message.tool_calls:
            continue
        existing = {}
        while index < len(messages) and messages[index].role == "tool":
            result = messages[index]
            existing[result.tool_call_id] = result
            index += 1
        for call in message.tool_calls:
            result = added.get(call.id, existing.get(call.id))
            if result is not None:
                output.append(result)
            elif cancel_missing and call.id != keep_pending:
                output.append(ChatMessageTool(
                    content="", tool_call_id=call.id, function=call.function,
                    error=ToolCallError("cancelled", "Not completed at the branch point; discarded on restart."),
                ))
    return output


def intervene(messages, tool_id, patch):
    if set(patch) - {"action", "reasoning", "text"}:
        raise ValueError("Patch fields must be action, reasoning, and/or text")
    matches = [(m, c) for m in messages if m.role == "assistant"
               for c in m.tool_calls or [] if c.id == tool_id]
    if len(matches) != 1:
        raise ValueError("Selected tool call is not uniquely present in the saved conversation")
    message, call = matches[0]
    if any(m.role == "tool" and m.tool_call_id == tool_id for m in messages):
        raise ValueError("Selected tool call has already committed")
    if "action" in patch:
        if not isinstance(patch["action"], dict):
            raise ValueError("Replacement action must be an object")
        action = dict(patch["action"])
        function = action.pop("action", None)
        if not isinstance(function, str):
            raise ValueError("Replacement action needs an 'action' tool name")
        call.function, call.arguments, call.parse_error = function, action, None
    for field, kind in (("reasoning", "reasoning"), ("text", "text")):
        if field not in patch:
            continue
        if not isinstance(patch[field], str):
            raise ValueError(f"{field} must be a string")
        content = message.content_list
        blocks = [c for c in content if c.type == kind]
        if field == "reasoning":
            if any(c.redacted or c.signature for c in blocks):
                raise ValueError("Cannot edit signed or redacted reasoning; use a text/history intervention")
            if not blocks:
                raise ValueError("This response has no visible reasoning block to edit")
            replacement = blocks[0].model_copy(update={"reasoning": patch[field]})
        else:
            replacement = ContentText(text=patch[field])
        first = next((i for i, c in enumerate(content) if c.type == kind), len(content))
        content = [c for c in content if c.type != kind]
        content.insert(min(first, len(content)), replacement)
        message.content = content
    return call


def export_bundle(source, sample_id, point_id, *, epoch=1, patch=None, seconds=None, max_steps=None):
    source = Path(source).resolve()
    log = read_eval_log(source, resolve_attachments=True)
    sample = select_sample(log, sample_id, epoch)
    archive = sample.metadata.get("swarm_checkpoints")
    if archive is not None:
        if archive.get("version") != 1:
            raise ValueError("Unsupported checkpoint archive version")
        selected = [p for p in archive["points"] if p["id"] == point_id]
        if len(selected) != 1:
            raise ValueError(f"Unknown branch point: {point_id}")
        catalog = archive["problems"]
        point = deepcopy(selected[0])
        point["contexts"] = {name: [deepcopy(archive["messages"][r]) for r in refs]
                             for name, refs in point["contexts"].items()}
    else:
        from .legacy import reconstruct
        point = reconstruct(sample, point_id)
        catalog = point.pop("problems")
    config = dict(sample.metadata["config"])
    if seconds is not None:
        if seconds <= 0:
            raise ValueError("--seconds must be positive")
        config["time_limit"] = point["world"]["elapsed_seconds"] + seconds
    if max_steps is not None:
        config["max_steps"] = max_steps
    Config.from_dict(config)
    patch = patch or {}
    target = point["agent"]
    contexts = {name: MESSAGES.validate_python(value) for name, value in point["contexts"].items()}
    call = intervene(contexts[target], point["tool_id"], patch)
    for name, messages in contexts.items():
        contexts[name] = insert_tool_results(
            messages, [], cancel_missing=True,
            keep_pending=call.id if name == target else None,
        )
    # Remove provider retry/server handles from the log; preserve generation settings.
    generate_config = log.eval.model_generate_config or log.eval.config
    from inspect_ai.model import GenerateConfig
    generation = {k: v for k, v in generate_config.model_dump(exclude_none=True).items()
                  if k in GenerateConfig.model_fields}
    bundle = {
        "version": 1, "benchmark": benchmark_digest(catalog), "problems": catalog, "config": config,
        "model": log.eval.model, "generate_config": generation,
        "world": point["world"], "memories": point["memories"],
        "contexts": {name: MESSAGES.dump_python(value, mode="json") for name, value in contexts.items()},
        "selected": {"agent": target, "tool_id": call.id, "function": call.function, "arguments": call.arguments},
        "provenance": {
            "source": str(source), "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "sample": sample.id, "epoch": sample.epoch, "point": point_id,
            "timestamp": point["timestamp"], "patch": patch,
            "policy": "keep committed effects; discard unfinished calls; restart active agents together",
            "seconds": seconds, "max_steps": max_steps,
        },
    }
    validate_bundle(bundle)
    return bundle


def validate_bundle(bundle):
    if bundle.get("version") != 1 or bundle.get("benchmark") != benchmark_digest(bundle.get("problems", {})):
        raise ValueError("Unsupported branch version or changed benchmark")
    config = Config.from_dict(bundle["config"])
    world = World(store=Store(), **bundle["world"])
    if world.schema_version != 1 or len(world.agents) != config.agents:
        raise ValueError("Incompatible world schema or agent count")
    if set(config.problem_ids) - bundle["problems"].keys():
        raise ValueError("Branch is missing problem definitions")
    for problem in bundle["problems"].values():
        Problem(**problem)
    selected = bundle["selected"]
    if selected["agent"] not in world.agents:
        raise ValueError("Unknown selected agent")
    if selected["agent"] not in bundle["contexts"]:
        raise ValueError("Missing selected agent conversation")
    if world.agents[selected["agent"]].status in {"finished", "step_limit", "model_stopped"}:
        raise ValueError("Selected agent has already stopped at this point")
    if world.elapsed_seconds >= config.time_limit:
        raise ValueError("No time remains; export with --seconds to set a continuation budget")
    if world.agents[selected["agent"]].step > config.max_steps:
        raise ValueError("Selected turn exceeds --max-steps")
    if set(bundle["contexts"]) - world.agents.keys():
        raise ValueError("Unknown agent in branch contexts")
    for name, data in bundle["contexts"].items():
        messages = MESSAGES.validate_python(data)
        if name == selected["agent"]:
            call = intervene(messages, selected["tool_id"], {})
            if call.function != selected["function"] or call.arguments != selected["arguments"]:
                raise ValueError("Selected action disagrees with saved messages")
    if any(not k.startswith("MemoryStore:") for k in bundle["memories"]):
        raise ValueError("Branch memory contains non-memory store keys")
    from .react_agent import researcher_tools
    from inspect_ai.tool import ToolDef, memory
    from jsonschema import ValidationError, validate

    swarm = Swarm(config, None, None, lambda _: None, world=world,
                  problems={k: Problem(**v) for k, v in bundle["problems"].items()})
    tools = [*researcher_tools(swarm, world.agents[selected["agent"]]),
             ToolDef(memory(instance=selected["agent"]))]
    definition = next((t for t in tools if t.name == selected["function"]), None)
    if definition is None:
        raise ValueError("Replacement tool is unavailable in this treatment")
    schema = definition.parameters.model_dump(exclude_none=True)
    schema["additionalProperties"] = False
    try:
        validate(selected["arguments"], schema)
    except ValidationError as error:
        raise ValueError(f"Invalid replacement arguments: {error.message}") from error
    return bundle


def restore_bundle(bundle, inspect_store, check, emit, researcher):
    validate_bundle(bundle)
    for key in list(inspect_store.keys()):
        if key.startswith(("World:", "MemoryStore:")):
            inspect_store.delete(key)
    for key, value in bundle["memories"].items():
        inspect_store.set(key, deepcopy(value))
    swarm = Swarm(Config.from_dict(bundle["config"]), check, None, emit, researcher=researcher,
                  world=World(store=inspect_store, **deepcopy(bundle["world"])),
                  problems={k: Problem(**v) for k, v in bundle["problems"].items()})
    swarm.resume_messages = {name: MESSAGES.validate_python(deepcopy(data))
                             for name, data in bundle["contexts"].items()}
    selected = bundle["selected"]
    swarm.resume_call = (selected["agent"], ToolCall(
        id=selected["tool_id"], function=selected["function"], arguments=deepcopy(selected["arguments"]),
    ))
    return swarm


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("list", "export"):
        sub = commands.add_parser(command)
        sub.add_argument("source", type=Path)
        sub.add_argument("--sample", required=True)
        sub.add_argument("--epoch", type=int, default=1)
        if command == "list":
            sub.add_argument("--agent")
            sub.add_argument("--function")
        else:
            sub.add_argument("--point", required=True)
            sub.add_argument("--patch", type=Path)
            sub.add_argument("--output", type=Path, required=True)
            sub.add_argument("--seconds", type=float)
            sub.add_argument("--max-steps", type=int)
    args = parser.parse_args()
    try:
        if args.command == "list":
            sample = select_sample(read_eval_log(args.source, resolve_attachments=True), args.sample, args.epoch)
            for point in points(sample):
                if (not args.agent or point["agent"] == args.agent) and (not args.function or point["function"] == args.function):
                    print(json.dumps(point))
        else:
            bundle = export_bundle(args.source, args.sample, args.point, epoch=args.epoch,
                                   patch=json.loads(args.patch.read_text()) if args.patch else None,
                                   seconds=args.seconds, max_steps=args.max_steps)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x") as handle:
                json.dump(bundle, handle, indent=2)
                handle.write("\n")
            print(args.output.resolve())
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
