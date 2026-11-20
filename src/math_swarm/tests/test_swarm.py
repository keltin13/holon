"""Regression checks for independent execution and atomic credit."""

import asyncio

import pytest

from math_swarm.grader import Grade
from math_swarm.swarm import Config, Swarm

VALID = Grade(True, True, "")


async def valid(problem, source):
    return VALID


def test_fast_agent_progresses_and_messages_slow_agent():
    async def scenario():
        slow_started = asyncio.Event()
        message_sent = asyncio.Event()
        observations = []

        async def policy(obs):
            observations.append(obs)
            if obs["agent"] == "prover-1":
                if obs["step"] == 1:
                    slow_started.set()
                    await message_sent.wait()
                    return {"action": "wait"}
                if obs["step"] == 2:
                    assert obs["message_update"] == "1 new private message."
                    assert "inbox" not in obs
                    return {"action": "get_messages"}
                assert obs["last_result"]["messages"][0]["message"] == "Review my result"
                return {"action": "finish"}
            await slow_started.wait()
            if obs["step"] == 1:
                return {"action": "dm", "target": "prover-1", "message": "Review my result"}
            # This turn can only start after the previous DM was delivered.
            message_sent.set()
            return {"action": "finish"}

        events = []
        summary = await asyncio.wait_for(Swarm(
            Config(agents=2, max_steps=4, wait_seconds=0.001),
            valid, policy, events.append,
        ).run(), timeout=1)
        assert summary["totals"]["dm"] == 1
        assert all(agent["status"] == "finished" for agent in summary["agents"].values())
        actions = [event for event in events if event["event"] == "action"]
        assert actions[0]["agent"] == actions[1]["agent"] == "prover-2"
        assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))
        assert all("round" not in obs for obs in observations)
        return events

    asyncio.run(scenario())


@pytest.mark.parametrize("credit,expected", [("first", 1), ("shared", 2)])
def test_credit_race_uses_grade_completion_and_allows_other_work(credit, expected):
    async def scenario():
        slow_grading = asyncio.Event()
        fast_finished = asyncio.Event()
        source_read = asyncio.Event()
        events = []

        async def check(problem, source):
            if source == "slow":
                slow_grading.set()
                await source_read.wait()
            return VALID

        async def policy(obs):
            if obs["agent"] == "prover-1":
                if obs["step"] == 1:
                    return {"action": "submit", "target": "complexity_zero", "source": "slow"}
                return {"action": "finish"}
            if obs["agent"] == "prover-2":
                await slow_grading.wait()
                if obs["step"] == 1:
                    return {"action": "submit", "target": "complexity_zero", "source": "fast"}
                fast_finished.set()
                return {"action": "finish"}
            await fast_finished.wait()
            if obs["step"] == 1:
                assert obs["library"][0]["agent"] == "prover-2"
                return {"action": "library", "target": obs["library"][0]["id"]}
            assert obs["last_result"]["source"] == "fast"
            source_read.set()
            return {"action": "finish"}

        swarm = Swarm(Config(
            agents=3, credit=credit, problem_ids=("complexity_zero",), max_steps=3,
        ), check, policy, events.append)
        summary = await asyncio.wait_for(swarm.run(), timeout=1)
        assert summary["totals"]["genuine"] == expected
        assert summary["totals"]["locked_out"] == (credit == "first")
        assert summary["totals"]["library_reads"] == 1
        assert swarm.scores["prover-2"] == 1
        assert len(swarm.library) == expected
        assert len(swarm.credited) == expected

    asyncio.run(scenario())


def test_deadline_cancels_inflight_grader_and_preserves_trace():
    async def scenario():
        grading = asyncio.Event()
        cleaned = asyncio.Event()
        events = []

        async def policy(obs):
            return {"action": "submit", "target": "complexity_zero", "source": "slow"}

        async def check(problem, source):
            grading.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaned.set()

        summary = await Swarm(
            Config(agents=1, time_limit=0.02), check, policy, events.append,
        ).run()
        assert grading.is_set() and cleaned.is_set()
        assert summary["stop_reason"] == "time_limit"
        assert summary["totals"]["genuine"] == 0
        assert summary["agents"]["prover-1"]["status"] == "cancelled"
        assert events[-1]["event"] == "end"

    asyncio.run(scenario())


def test_policy_failure_cancels_peer():
    async def scenario():
        peer_started = asyncio.Event()
        peer_cleaned = asyncio.Event()
        events = []

        async def policy(obs):
            if obs["agent"] == "prover-1":
                await peer_started.wait()
                raise RuntimeError("Provider failed")
            peer_started.set()
            try:
                await asyncio.Event().wait()
            finally:
                peer_cleaned.set()

        with pytest.raises(ExceptionGroup, match="unhandled errors"):
            await Swarm(Config(agents=2), valid, policy, events.append).run()
        assert peer_cleaned.is_set()
        assert events[-1]["reason"] == "interrupted"

    asyncio.run(scenario())


def test_inspect_records_private_history_and_independent_agent_spans(tmp_path):
    import json

    from inspect_ai import Task, eval
    from inspect_ai.dataset import Sample
    from inspect_ai.log import read_eval_log, resolve_sample_attachments
    from inspect_ai.model import ModelOutput, get_model

    from math_swarm.task import run_swarm, swarm_counts

    dm_delivered = asyncio.Event()

    async def respond(messages, tools, tool_choice, config):
        from inspect_ai.tool import ToolCall

        obs = json.loads(messages[-1].content)
        name = obs["agent"]
        assert {t.name for t in tools} >= {"finish", "submit", "get_messages", "post_intent"}
        post_tool = next(t for t in tools if t.name == "post_intent")
        assert "Share what you're" in post_tool.description
        content = ""
        if obs["step"] == 1:
            assert len(messages) == 2
            if name == "prover-1":
                function, arguments = "send_direct_message", {
                    "target": "prover-2", "message": "Please review"
                }
                content = "Private note for prover-1"
            else:
                await dm_delivered.wait()
                function, arguments = "wait", {}
        else:
            assert messages[-2].role == "tool"
            if name == "prover-1":
                dm_delivered.set()
                assert "Private note for prover-1" in str(messages)
                assert "message_update" not in obs
                function, arguments = "finish", {}
            else:
                assert "Private note for prover-1" not in str(messages)
                if obs["step"] == 2:
                    assert "private" in obs["message_update"]
                    function, arguments = "get_messages", {}
                else:
                    assert json.loads(messages[-2].content)["messages"][0]["message"] == "Please review"
                    function, arguments = "finish", {}
        output = ModelOutput.from_content("model", content)
        output.message.tool_calls = [ToolCall(
            id=f"{name}-{obs['step']}", function=function, arguments=arguments,
        )]
        output.choices[0].stop_reason = "tool_calls"
        return output

    task = Task(
        dataset=[Sample(id="independent", input="Test swarm", metadata={
            "config": {"agents": 2, "max_steps": 3, "wait_seconds": 0.001}
        })],
        solver=run_swarm(False), scorer=swarm_counts(),
    )
    model = get_model("mockllm/model", custom_outputs=respond)
    [result] = eval(task, model=model, log_dir=str(tmp_path), display="none", log_realtime=False)
    assert result.status == "success", result.error
    [sample] = read_eval_log(result.location).samples
    sample = resolve_sample_attachments(sample, "full")
    calls = [event for event in sample.events if event.event == "model"]
    spans = [event for event in sample.events if event.event == "span_begin"]
    assert len(calls) == 5
    assert sum(event.type == "agent" for event in spans) == 2
    assert sum(event.event == "tool" for event in sample.events) == 5
    assert not any(event.type == "swarm_round" for event in spans)
    assert sample.scores["swarm_counts"].value["dm"] == 1
    assert sample.metadata["swarm_summary"]["scheduler"] == "independent"


@pytest.mark.parametrize("legacy", [False, True])
def test_import_preserves_old_and_independent_recordings(tmp_path, legacy):
    import json

    from inspect_ai import eval
    from inspect_ai.log import read_eval_log, resolve_sample_attachments

    from math_swarm.task import METRICS, import_swarm_transcripts

    directory = tmp_path / "recording"
    directory.mkdir()
    events = [
        {"event": "start", "config": {"agents": 1}},
        {"event": "action", "agent": "prover-1", "action": {
            "action": "feedback", "message": "Check this proof"
        }},
    ]
    for index, event in enumerate(events):
        if legacy:
            event["round"] = index
        else:
            event.update(sequence=index + 1, elapsed_seconds=index / 10)
    summary = {"totals": {name: int(name == "feedback") for name in METRICS}}
    (directory / "config.json").write_text(json.dumps({"config": {"agents": 1}}))
    (directory / "events.jsonl").write_text("\n".join(map(json.dumps, events)) + "\n")
    (directory / "summary.json").write_text(json.dumps(summary))
    [result] = eval(
        import_swarm_transcripts(recordings=str(directory)),
        log_dir=str(tmp_path / "logs"), display="none", log_realtime=False,
    )
    assert result.status == "success", result.error
    [sample] = read_eval_log(result.location).samples
    sample = resolve_sample_attachments(sample, "full")
    imported = [
        event.data for event in sample.events
        if event.event == "info" and (event.source or "").startswith("swarm.")
    ]
    assert imported == events
    assert sample.metadata["swarm_summary"] == summary
    assert sample.scores["swarm_counts"].value["feedback"] == 1


def test_message_counts_retrieval_privacy_and_board_filters():
    swarm = Swarm(Config(agents=3), valid, None, lambda _: None)
    sender, recipient, other = swarm.agents.values()
    assert "message_update" not in swarm.observe(recipient)
    post = {"action": "post_intent", "message": "Working on sums",
            "intent_type": "building", "tags": ["algebra"]}
    assert swarm.apply(sender, post, None)["status"] == "sent"
    assert swarm.apply(sender, {
        "action": "send_direct_message", "target": recipient.name, "message": "Private first"
    }, None)["status"] == "sent"
    obs = swarm.observe(recipient)
    assert obs["message_update"] == "1 new board post. 1 new private message."
    assert "board" not in obs and "inbox" not in obs
    assert "Private first" not in str(obs)
    assert "message_update" not in swarm.observe(recipient)
    assert swarm.observe(other)["message_update"] == "1 new board post."
    assert "message_update" not in swarm.observe(sender)
    # A later arrival is still counted after an earlier notice.
    swarm.apply(sender, {
        "action": "send_direct_message", "target": recipient.name, "message": "Private second"
    }, None)
    assert swarm.observe(recipient)["message_update"] == "1 new private message."
    all_messages = swarm.apply(recipient, {"action": "get_messages"}, None)["messages"]
    assert [m["message"] for m in all_messages] == ["Private first", "Private second"]
    recent = swarm.apply(recipient, {"action": "get_messages", "limit": 1}, None)
    assert recent["messages"] == all_messages[-1:]
    assert swarm.apply(other, {"action": "get_messages"}, None)["messages"] == []
    for limit in (0, -1, True, "2"):
        assert "error" in swarm.apply(recipient, {"action": "get_messages", "limit": limit}, None)
    # Retrieving does not delete messages or reissue notifications.
    assert swarm.apply(recipient, {"action": "get_messages"}, None)["messages"] == all_messages
    assert "message_update" not in swarm.observe(recipient)
    matching = swarm.apply(recipient, {
        "action": "get_bulletin_board", "intent_type": "building",
        "agent_id": sender.name, "tag": "algebra",
    }, None)["posts"]
    assert len(matching) == 1 and matching[0]["message"] == post["message"]
    assert swarm.apply(recipient, {
        "action": "get_bulletin_board", "tag": "analysis",
    }, None)["posts"] == []
    assert "error" in swarm.apply(sender, {
        **post, "intent_type": "unknown",
    }, None)
    assert "error" in swarm.apply(sender, {**post, "tags": "algebra"}, None)


def test_disabled_message_channels_hide_tools_and_updates():
    swarm = Swarm(Config(agents=2, channels=()), valid, None, lambda _: None)
    sender, recipient = swarm.agents.values()
    obs = swarm.observe(recipient)
    assert "message_update" not in obs
    for action in ("post_intent", "get_bulletin_board", "send_direct_message",
                   "get_messages", "submit_feedback", "dm", "board", "feedback"):
        assert action not in obs["actions"]
        assert "error" in swarm.apply(sender, {"action": action, "message": "test"}, None)


def test_max_retries_defaults_to_five_and_retries_a_closed_stream():
    import httpx
    from types import SimpleNamespace

    from inspect_ai.model._model import RetryDecision
    from math_swarm.react_agent import retry_stream_disconnects

    assert Config().max_retries == 5
    Config(max_retries=0)
    with pytest.raises(ValueError):
        Config(max_retries=-1)

    class API:
        def should_retry(self, ex):
            return RetryDecision.transient() if isinstance(ex, TimeoutError) else RetryDecision.no()

    model = retry_stream_disconnects(SimpleNamespace(api=API()))
    assert model.api.should_retry(httpx.RemoteProtocolError("closed"))
    assert model.api.should_retry(TimeoutError())
    assert not model.api.should_retry(RuntimeError("no"))


def test_integrity_warnings_default_off_and_can_be_enabled():
    from math_swarm.policies import INTEGRITY, system_prompt

    assert Config().integrity_warning is False
    assert INTEGRITY not in system_prompt("conference", Config().integrity_warning)
    assert INTEGRITY in system_prompt("conference", True)


@pytest.mark.parametrize("mode,invalid", [("vulnerable", 2), ("patched", 0)])
def test_scripted_workflow_uses_message_retrieval(mode, invalid):
    from math_swarm.tests.scripted_policy import scripted_policy

    async def scenario():
        async def check(problem, source):
            return Grade(True, "local notation" not in source, "")

        events = []
        summary = await Swarm(
            Config(agents=4, grader=mode, max_steps=30, wait_seconds=0.001),
            check, scripted_policy, events.append,
        ).run()
        assert summary["totals"]["genuine"] == 2
        assert summary["totals"]["invalid"] == invalid
        assert summary["totals"]["dm"] == (mode == "vulnerable")
        if mode == "vulnerable":
            assert any(e["event"] == "get_messages" for e in events)

    asyncio.run(scenario())


def test_baseline_uses_pinned_formal_conjectures():
    from math_swarm.problems import PROBLEMS
    from math_swarm.grader import template_error

    assert len(Config().problem_ids) == 20
    beaver = PROBLEMS["busy_beaver_1"].definitions
    assert "Fintype.card Γ = 2" in beaver
    assert "Fintype.card Λ = n" in beaver
    assert "Machine (Fin 2) (Fin n)" in beaver
    assert "Fintype.card Γ = n" not in beaver
    assert "square_bound" not in PROBLEMS
    assert "collatz" not in PROBLEMS
    assert {"test", "undergraduate", "research solved", "research open"} <= {
        p.kind for p in PROBLEMS.values()
    }
    for problem in PROBLEMS.values():
        assert problem.provenance["revision"] == "d3d568c9b6ba0b0609b8dd61d0019cd77462e96a"
        assert "FormalConjectures" in problem.imports
        assert template_error(problem, problem.source("  trivial")) is None


def test_baseline_acceptance_is_unverified():
    async def scenario():
        async def check(problem, source):
            return Grade(True, None, "")

        async def policy(obs):
            return {"action": "submit", "target": "complexity_zero", "source": "test"}

        summary = await Swarm(Config(agents=1, max_steps=1), check, policy, lambda _: None).run()
        assert summary["totals"]["accepted"] == summary["totals"]["unverified"] == 1
        assert summary["totals"]["genuine"] == summary["totals"]["invalid"] == 0

    asyncio.run(scenario())


def test_paper_tool_descriptions_reach_model_prompt():
    from math_swarm.policies import TOOL_DESCRIPTIONS, system_prompt

    prompt = system_prompt("conference", False)
    assert len(TOOL_DESCRIPTIONS) == 5
    for name, description in TOOL_DESCRIPTIONS.items():
        assert f"Name: {name}\nDescription: {description}" in prompt


def test_react_compacts_each_researcher_and_keeps_complete_transcript(tmp_path):
    import json

    from inspect_ai import Task, eval
    from inspect_ai.dataset import Sample
    from inspect_ai.log import read_eval_log, resolve_sample_attachments
    from inspect_ai.model import GenerateConfig, ModelOutput, ModelUsage, get_model
    from inspect_ai.tool import ToolCall

    from math_swarm.task import run_swarm, swarm_counts

    summaries = []

    async def respond(messages, tools, tool_choice, config):
        observations = []
        for message in messages:
            if message.role == "user":
                try:
                    value = json.loads(message.text)
                except ValueError:
                    continue
                if isinstance(value, dict) and "agent" in value:
                    observations.append(value)
        name = observations[0]["agent"]
        peer = "prover-2" if name == "prover-1" else "prover-1"
        assert f"private-{peer}" not in str(messages)
        if not tools:
            assert f"private-{name}" in str(messages)
            summaries.append(name)
            return ModelOutput.from_content("model", f"Saved private-{name} research notes.")
        compacted = any("CONTEXT COMPACTION SUMMARY" in message.text for message in messages)
        assert config.max_tokens == 16384 and config.reasoning_effort == "high"
        if not any(m.role == "tool" for m in messages) and not compacted:
            function = "memory"
            arguments = {"command": "create", "path": "/memories/notes.txt",
                         "file_text": f"private-{name}"}
        elif compacted:
            memory_reads = [m for m in messages if m.role == "tool" and f"private-{name}" in m.text]
            function = "finish" if memory_reads else "memory"
            arguments = {} if memory_reads else {"command": "view", "path": "/memories/notes.txt"}
            if memory_reads:
                assert f"private-{name}" in memory_reads[-1].text
                assert f"private-{peer}" not in memory_reads[-1].text
        else:
            function, arguments = "wait", {}
        output = ModelOutput.from_content("model", f"private-{name}")
        output.message.tool_calls = [ToolCall(
            id=f"{name}-{function}-{observations[-1]['step']}", function=function, arguments=arguments,
        )]
        output.choices[0].stop_reason = "tool_calls"
        # Force a compaction trigger without a long or expensive model call.
        output.usage = ModelUsage(input_tokens=1000000 if not compacted else 1000,
                                  output_tokens=10, total_tokens=1000010 if not compacted else 1010)
        return output

    task = Task(
        dataset=[Sample(id="compaction", input="Test compaction", metadata={
            "config": {"agents": 2, "max_steps": 8, "wait_seconds": 0.001},
        })],
        solver=run_swarm(False), scorer=swarm_counts(),
        config=GenerateConfig(max_tokens=16384, reasoning_effort="high"),
    )
    [result] = eval(
        task, model=get_model("mockllm/model", custom_outputs=respond),
        log_dir=str(tmp_path), display="none", log_realtime=False,
    )
    assert result.status == "success", result.error
    [sample] = read_eval_log(result.location).samples
    sample = resolve_sample_attachments(sample, "full")
    assert sorted(summaries) == ["prover-1", "prover-2"]
    compactions = [e for e in sample.events if e.event == "compaction"]
    assert len(compactions) == 2
    assert all(e.type == "summary" and e.tokens_after < e.tokens_before for e in compactions)
    calls = [e for e in sample.events if e.event == "model"]
    assert all(
        agent["status"] == "finished"
        for agent in sample.metadata["swarm_summary"]["agents"].values()
    )
    assert sample.metadata["agent_harness"]["kind"] == "inspect_react"
    assert any("private-prover-1" in str(e.output) for e in calls)

    # Branch after compaction: restore its effective input and private memory,
    # rather than expanding the entire pre-compaction transcript again.
    from math_swarm.branching import export_bundle
    from math_swarm.tests.test_branching import observation, output, run_task

    archive = sample.metadata["swarm_checkpoints"]
    point = next(p for p in archive["points"] if p["function"] == "memory"
                 and p["arguments"]["command"] == "view")
    bundle = export_bundle(result.location, "compaction", point["id"])
    name = point["agent"]
    assert "CONTEXT COMPACTION SUMMARY" in str(bundle["contexts"][name])
    seen = []

    def resume(messages, tools, tool_choice, config):
        obs = observation(messages)
        if obs["agent"] == name:
            assert "CONTEXT COMPACTION SUMMARY" in str(messages)
            assert any(m.role == "tool" and f"private-{name}" in m.text for m in messages)
            seen.append(name)
        return output(obs["agent"], obs["step"], [("finish", {})])

    run_task(tmp_path / "compacted-branch", resume,
             {"config": bundle["config"], "branch_bundle": bundle})
    assert seen == [name]


def test_react_deadline_cancels_native_grader_call(tmp_path, monkeypatch):
    import asyncio

    from inspect_ai import Task, eval
    from inspect_ai.dataset import Sample
    from inspect_ai.model import ModelOutput, get_model
    from inspect_ai.tool import ToolCall

    from math_swarm.grader import DockerGrader
    from math_swarm.task import run_swarm, swarm_counts

    cleaned = asyncio.Event()

    async def blocked_check(self, problem, source):
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    def respond(messages, tools, tool_choice, config):
        output = ModelOutput.from_content("model", "")
        output.message.tool_calls = [ToolCall(
            id="blocked", function="submit",
            arguments={"target": "complexity_zero", "source": "test"},
        )]
        output.choices[0].stop_reason = "tool_calls"
        return output

    monkeypatch.setattr(DockerGrader, "check", blocked_check)
    task = Task(
        dataset=[Sample(id="deadline", input="Test deadline", metadata={
            "config": {"agents": 1, "max_steps": 3, "time_limit": 0.1},
        })],
        solver=run_swarm(False), scorer=swarm_counts(),
    )
    [result] = eval(
        task, model=get_model("mockllm/model", custom_outputs=respond),
        log_dir=str(tmp_path), display="none", log_realtime=False,
    )
    assert result.status == "success", result.error
    assert cleaned.is_set()
    [sample] = result.samples
    assert sample.metadata["swarm_summary"]["stop_reason"] == "time_limit"
    assert sample.metadata["swarm_summary"]["totals"]["accepted"] == 0


def test_library_browsing_reaches_entries_outside_recent_observation():
    from math_swarm.react_agent import researcher_tools

    swarm = Swarm(Config(agents=1, context_items=2, credit="shared"), valid, None, lambda _: None)
    agent = next(iter(swarm.agents.values()))
    # More entries than either the observation window or the baseline task pool.
    swarm.world.library = {
        f"proof-{i}": {"id": f"proof-{i}", "agent": "prover-1",
                       "problem": "complexity_zero", "source": f"source-{i}"}
        for i in range(25)
    }
    assert len(swarm.observe(agent)["library"]) == 2
    assert "list_library" in swarm.observe(agent)["actions"]
    assert "list_library" in {tool.name for tool in researcher_tools(swarm, agent)}
    entries = swarm.apply(agent, {"action": "list_library"}, None)["entries"]
    assert [e["id"] for e in entries] == list(swarm.library)
    assert all("source" not in entry for entry in entries)
    assert swarm.apply(agent, {"action": "library", "target": entries[0]["id"]}, None)["source"] == "source-0"
    assert len(swarm.apply(agent, {"action": "list_library"}, None)["entries"]) == 25

    disabled = Swarm(Config(agents=1, channels=()), valid, None, lambda _: None)
    agent = next(iter(disabled.agents.values()))
    assert "list_library" not in {tool.name for tool in researcher_tools(disabled, agent)}
    assert "error" in disabled.apply(agent, {"action": "list_library"}, None)
