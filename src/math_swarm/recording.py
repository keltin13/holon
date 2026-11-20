"""Small branch snapshots alongside native Inspect model/tool/store events."""

from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
from functools import wraps
import hashlib
import json
import time

from inspect_ai.log import transcript
from inspect_ai.agent import AgentState
from inspect_ai.model import ChatMessageTool
from inspect_ai.tool import ToolDef
from inspect_ai.util import store


def actor_map(events):
    spans = {e.id: e for e in events if e.event == "span_begin"}

    def actor(event):
        span_id = event.span_id
        seen = set()
        while span_id in spans and span_id not in seen:
            seen.add(span_id)
            span = spans[span_id]
            if span.type in {"agent", "swarm_agent"} and span.name.startswith("prover-"):
                return span.name
            span_id = span.parent_id
        return None

    return actor


def research_calls(events, actor):
    """Compaction calls have no research tools and aren't research turns."""
    return [e for e in events if e.event == "model" and e.tools and actor(e)]


def effective_messages(state, call):
    """Keep the actual compacted input plus the live suffix after that call."""
    if call is None:
        return deepcopy(list(state.messages))
    output_id = call.output.message.id
    for index, message in enumerate(state.messages):
        if message.id == output_id:
            return deepcopy(list(call.input) + list(state.messages[index:]))
    # An in-flight call has not appended its output to AgentState. Its input
    # contains the complete context at that point, including any compaction.
    return deepcopy(list(call.input))


def add_receipts(messages, receipts):
    """Attach committed results even if execute_tools hasn't returned its batch."""
    result = []
    for index, message in enumerate(messages):
        result.append(message)
        if message.role != "assistant" or not message.tool_calls:
            continue
        end = index + 1
        existing = set()
        while end < len(messages) and messages[end].role == "tool":
            existing.add(messages[end].tool_call_id)
            end += 1
        for call in message.tool_calls:
            key = (message.id, call.id)
            if call.id not in existing and key in receipts:
                receipt = receipts[key]
                result.append(deepcopy(receipt) if isinstance(receipt, ChatMessageTool)
                              else ChatMessageTool(content=receipt, tool_call_id=call.id,
                                                   function=call.function))
    return result


class Recorder:
    def __init__(self, swarm, metadata):
        self.swarm = swarm
        self.archive = {"version": 1, "messages": {}, "points": [],
                        "problems": {k: asdict(v) for k, v in swarm.problems.items()}}
        metadata["swarm_checkpoints"] = self.archive
        self.active = {}
        self.receipts = {name: {} for name in swarm.agents}

    def commit(self, name, content):
        key = self.active.get(name)
        if key is not None:
            self.receipts[name][key] = content

    def before(self, name, function):
        events = list(transcript().events)
        actor = actor_map(events)
        call = next((e for e in reversed(events) if e.event == "tool"
                     and e.function == function and actor(e) == name and e.completed is None), None)
        if call is None:
            raise RuntimeError("Research tools must execute through Inspect's tool runner")
        latest = {actor(e): e for e in research_calls(events, actor)}
        message = next(m for m in reversed(self.swarm.agent_states[name].messages)
                       if m.role == "assistant" and any(c.id == call.id for c in m.tool_calls or []))
        self.active[name] = (message.id, call.id)
        contexts = {}
        states = {name: AgentState(messages=messages) for name, messages in self.swarm.resume_messages.items()}
        states.update(self.swarm.agent_states)
        for agent_name, state in states.items():
            messages = add_receipts(
                effective_messages(state, latest.get(agent_name)), self.receipts[agent_name],
            )
            refs = []
            for message in messages:
                data = message.model_dump(mode="json", exclude_none=True)
                key = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
                self.archive["messages"].setdefault(key, data)
                refs.append(key)
            contexts[agent_name] = refs
        self.swarm.world.elapsed_seconds = time.monotonic() - self.swarm.started
        point = {
            "id": f"point-{len(self.archive['points']) + 1:06d}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "agent": name, "step": self.swarm.agents[name].step,
            "tool_id": call.id, "tool_event": call.uuid,
            "function": function, "arguments": deepcopy(call.arguments),
            "world": self.swarm.world.model_dump(mode="json"),
            "memories": deepcopy({k: v for k, v in store().items() if k.startswith("MemoryStore:")}),
            "contexts": contexts,
        }
        self.archive["points"].append(point)
        # The bulk snapshots are in sample metadata, not repeated info cards.
        transcript().info(
            f"Branch point {point['id']}: {name}, turn {point['step']}, before {function}",
            source="swarm.branch_point",
        )
        return point

    def wrap(self, name, definition):
        definition = definition if isinstance(definition, ToolDef) else ToolDef(definition)

        @wraps(definition.tool)
        async def execute(*args, **kwargs):
            self.before(name, definition.name)
            try:
                result = await definition.tool(*args, **kwargs)
                self.commit(name, result)
                return result
            finally:
                self.active.pop(name, None)

        return ToolDef(
            execute, name=definition.name, description=definition.description,
            parameters=definition.parameters, parallel=False, viewer=definition.viewer,
            model_input=definition.model_input, options=definition.options,
        )
