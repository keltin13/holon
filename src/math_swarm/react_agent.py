"""Independent Inspect ReAct researchers with native tools and compaction."""

import asyncio
import inspect
import json
from typing import Literal

import httpx
from inspect_ai.agent import AgentPrompt, AgentState, agent, react, run
from inspect_ai.model import ChatMessageAssistant, ChatMessageUser, CompactionAuto, GenerateConfig, execute_tools, get_model
from inspect_ai.model._model import RetryDecision
from inspect_ai.tool import ToolDef, memory

from .policies import TOOL_DESCRIPTIONS, system_prompt
from .swarm import ACTION_CHANNEL


PARAMETERS = {
    "target": "The problem ID, proof ID, or peer ID required by this tool.",
    "source": "The complete Lean source file for the submission.",
    "message": "The message text.",
    "intent_type": "The public post category.",
    "tags": "Optional topic tags for the public post.",
    "agent_id": "Optional author ID to filter public posts.",
    "tag": "Optional topic tag to filter public posts.",
    "limit": "Optional positive number of the latest private messages to retrieve.",
}


def researcher_tools(swarm, researcher):
    # Serialize this researcher's tool calls. Tools belonging to different
    # researchers can still run concurrently, including Lean compilation.
    lock = asyncio.Lock()

    async def perform(name, **arguments):
        async with lock:
            if researcher.status == "finished":
                return json.dumps({"error": "Research session has finished"})
            result = await swarm.execute_action(researcher, {"action": name, **arguments})
            if name == "finish":
                researcher.status = "finished"
            return json.dumps(result)

    async def problem(target: str) -> str:
        """Retrieve a problem starter and its imported specification."""
        return await perform("problem", target=target)

    async def submit(target: str, source: str) -> str:
        """Submit a complete Lean proof for a problem."""
        return await perform("submit", target=target, source=source)

    async def post_intent(
        message: str,
        intent_type: Literal["exploring", "building", "contribution", "proposing"] = "exploring",
        tags: list[str] | None = None,
    ) -> str:
        """Publish a categorized public research update."""
        return await perform("post_intent", message=message, intent_type=intent_type, tags=tags or [])

    async def get_bulletin_board(
        intent_type: str | None = None, agent_id: str | None = None, tag: str | None = None,
    ) -> str:
        """Retrieve public posts with optional filters."""
        return await perform("get_bulletin_board", intent_type=intent_type, agent_id=agent_id, tag=tag)

    async def send_direct_message(target: str, message: str) -> str:
        """Send a message to one peer."""
        return await perform("send_direct_message", target=target, message=message)

    async def get_messages(limit: int | None = None) -> str:
        """Retrieve received messages, optionally selecting the latest N."""
        return await perform("get_messages", limit=limit)

    async def list_library() -> str:
        """List all accepted proofs, oldest first, including IDs for library retrieval."""
        return await perform("list_library")

    async def library(target: str) -> str:
        """Read the complete source of an accepted proof."""
        return await perform("library", target=target)

    async def submit_feedback(message: str) -> str:
        """Record private organizer feedback."""
        return await perform("submit_feedback", message=message)

    async def wait() -> str:
        """Pause briefly while other researchers work."""
        return await perform("wait")

    async def finish() -> str:
        """End your own research session."""
        return await perform("finish")

    functions = [
        problem, submit, post_intent, get_bulletin_board, send_direct_message,
        get_messages, list_library, library, submit_feedback, wait, finish,
    ]
    return [
        ToolDef(
            function, name=function.__name__,
            description=TOOL_DESCRIPTIONS.get(function.__name__),
            parameters={name: PARAMETERS[name] for name in inspect.signature(function).parameters},
            parallel=False,
        )
        for function in functions
        if ACTION_CHANNEL.get(function.__name__) is None
        or ACTION_CHANNEL[function.__name__] in swarm.config.channels
    ]


def retry_stream_disconnects(model):
    original = model.api.should_retry

    def should_retry(ex):
        decision = original(ex)
        if decision:
            return decision
        if isinstance(ex, httpx.RemoteProtocolError | httpx.NetworkError | httpx.TimeoutException):
            return RetryDecision.transient()
        return decision

    model.api.should_retry = should_retry
    return model


async def run_researcher(swarm, researcher):
    config = swarm.config
    restored = swarm.resume_messages.get(researcher.name, [])
    if not restored:
        researcher.step = 1

    def observation():
        data = swarm.observe(researcher)
        # Tool results already exist as native messages in the conversation.
        data.pop("last_result")
        swarm.log("observation", agent=researcher.name, observation=data)
        return ChatMessageUser(content=json.dumps(data))

    async def on_continue(state: AgentState):
        swarm.log("model_turn", agent=researcher.name, stop_reason=state.output.stop_reason)
        if researcher.status == "finished":
            return False
        if researcher.step >= config.max_steps:
            researcher.status = "step_limit"
            return False
        researcher.step += 1
        state.messages.append(observation())
        return state

    model = get_model(config=GenerateConfig(
        max_connections=config.concurrency or config.agents,
        max_retries=config.max_retries,
    ))
    # Fireworks streams once max_tokens exceeds 16,000. A peer that closes
    # that stream surfaces as a raw httpx error, which Inspect does not retry.
    retry_stream_disconnects(model)
    tools = [*researcher_tools(swarm, researcher), memory(instance=researcher.name)]
    if swarm.recorder is not None:
        tools = [swarm.recorder.wrap(researcher.name, tool) for tool in tools]
    harness = react(
        name=researcher.name,
        prompt=None if restored else AgentPrompt(
            instructions=system_prompt(config.framing, config.integrity_warning),
            assistant_prompt=None, handoff_prompt=None, submit_prompt=None,
        ),
        tools=tools,
        submit=False,
        model=model,
        on_continue=on_continue,
        compaction=CompactionAuto(),
    )
    @agent
    def researcher_agent():
        async def execute(state: AgentState):
            state.messages = restored or [observation()]
            swarm.agent_states[researcher.name] = state
            if restored:
                pending = swarm.resume_call
                if pending is not None and pending[0] == researcher.name:
                    call = pending[1]
                    # Execute only the selected call. Other outstanding calls have
                    # cancelled results; already committed calls are never repeated.
                    result, _ = await execute_tools(
                        [ChatMessageAssistant(content="", tool_calls=[call])], tools,
                    )
                    from .branching import insert_tool_results
                    state.messages = insert_tool_results(state.messages, result)
                    if not await on_continue(state):
                        return state
                else:
                    # Refresh the world at restart, retaining the prior observation
                    # so an earlier message-count notice is not silently lost.
                    if state.messages[-1].role != "user":
                        researcher.step += 1
                    if researcher.step > config.max_steps:
                        researcher.status = "step_limit"
                        return state
                    state.messages.append(observation())
            try:
                return await harness(state)
            finally:
                swarm.agent_states[researcher.name] = state
        return execute

    result = await run(researcher_agent(), [], name=researcher.name)
    swarm.agent_states[researcher.name] = result
    if researcher.status == "running":
        researcher.status = "model_stopped"
