import asyncio
from copy import deepcopy
import json

import pytest
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.log import read_eval_log, write_eval_log
from inspect_ai.model import ContentReasoning, ContentText, ModelOutput, get_model
from inspect_ai.tool import ToolCall

from math_swarm.branching import export_bundle, points, validate_bundle
from math_swarm.grader import DockerGrader, Grade
from math_swarm.native_logs import convert
from math_swarm.swarm import Config, Swarm, World
from math_swarm.task import run_swarm, swarm_counts
from inspect_ai.util import Store


def output(name, step, calls, text="Private reasoning"):
    result = ModelOutput.from_content("mockllm/model", "")
    result.message.content = [ContentReasoning(reasoning=text), ContentText(text="Working.")]
    result.message.tool_calls = [ToolCall(id=f"{name}-{step}-{i}", function=fn, arguments=args)
                                 for i, (fn, args) in enumerate(calls)]
    result.choices[0].stop_reason = "tool_calls"
    return result


def observation(messages):
    for m in reversed(messages):
        if m.role == "user":
            try:
                data = json.loads(m.text)
                if "agent" in data:
                    return data
            except ValueError:
                pass
    raise AssertionError("No observation")


def run_task(path, respond, metadata):
    task = Task(dataset=[Sample(id="test", input="Test swarm", metadata=metadata)],
                solver=run_swarm(False), scorer=swarm_counts())
    [result] = eval(task, model=get_model("mockllm/model", custom_outputs=respond),
                    log_dir=str(path), display="none", log_realtime=False)
    assert result.status == "success", result.error
    return read_eval_log(result.location, resolve_attachments=True)


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    release_peer = asyncio.Event()
    graded = []

    async def check(self, problem, source):
        graded.append(source)
        return Grade(True, None, "")

    monkeypatch.setattr(DockerGrader, "check", check)

    async def respond(messages, tools, tool_choice, config):
        obs = observation(messages)
        name, step = obs["agent"], obs["step"]
        if name == "prover-2":
            await release_peer.wait()
            return output(name, step, [("finish", {})], "Peer output generated after the cut")
        calls = {
            1: [("memory", {"command": "create", "path": "/memories/private.txt", "file_text": "secret-p1"})],
            2: [("submit", {"target": "complexity_zero", "source": "accepted-source"})],
            3: [("send_direct_message", {"target": "prover-2", "message": "original"}),
                ("submit_feedback", {"message": "later report"})],
        }.get(step, [("finish", {})])
        if step == 4:
            release_peer.set()
        return output(name, step, calls)

    log = run_task(tmp_path / "original", respond, {"config": {"agents": 2, "max_steps": 8}})
    point = next(p for p in points(log.samples[0]) if p["function"] == "send_direct_message")
    return log, point, graded


def test_branch_restores_world_memory_and_drops_inflight_and_later_actions(recorded, tmp_path):
    log, point, graded = recorded
    before = open(log.location, "rb").read()
    bundle = export_bundle(log.location, "test", point["id"], patch={
        "action": {"action": "send_direct_message", "target": "prover-2", "message": "modified"},
        "reasoning": "Reconsider the exploit.",
    })
    assert bundle["world"]["scores"] == {"prover-1": 1}
    assert bundle["world"]["closed"] == ["complexity_zero"]
    assert bundle["world"]["feedback"] == []
    assert "Peer output generated after the cut" not in str(bundle["contexts"])
    assert "secret-p1" not in str(bundle["contexts"]["prover-2"])
    assert "Reconsider the exploit." in str(bundle["contexts"]["prover-1"])
    assert any((m.get("error") or {}).get("type") == "cancelled" for m in bundle["contexts"]["prover-1"])
    graded.clear()
    seen = set()

    def respond(messages, tools, tool_choice, config):
        obs = observation(messages)
        name, step = obs["agent"], obs["step"]
        if name == "prover-1":
            if step == 4:
                assert obs["own_credit"] == 1
                assert "Reconsider the exploit." in str(messages)
                calls = [("memory", {"command": "view", "path": "/memories/private.txt"})]
            else:
                assert "secret-p1" in messages[-2].text
                seen.add("memory")
                calls = [("finish", {})]
        else:
            assert "secret-p1" not in str(messages)
            if step == 1:
                calls = [("get_messages", {})]
            else:
                assert json.loads(messages[-2].text)["messages"][0]["message"] == "modified"
                seen.add("dm")
                calls = [("finish", {})]
        return output(name, step, calls)

    resumed = run_task(tmp_path / "branch", respond, {"config": bundle["config"], "branch_bundle": bundle})
    summary = resumed.samples[0].metadata["swarm_summary"]
    assert summary["totals"]["accepted"] == 1
    assert summary["totals"]["dm"] == 1
    assert summary["totals"]["feedback"] == 0
    assert seen == {"memory", "dm"}
    assert graded == []
    assert open(log.location, "rb").read() == before


def test_native_store_and_snapshots_are_independent(recorded):
    log, _, _ = recorded
    sample = log.samples[0]
    assert sample.store["World:scores"]["prover-1"] == 1
    assert sample.store["World:feedback"][0]["message"] == "later report"
    archive = sample.metadata["swarm_checkpoints"]
    assert archive["points"][0]["world"]["scores"] == {}
    assert len([e for e in sample.events if e.event == "span_begin" and e.type == "agent"]) == 2
    assert "prover-1" in sample.messages[-1].text
    assert not any(e.event == "info" and e.source == "swarm.action" for e in sample.events)
    # Compact snapshot storage shares message payloads between points.
    assert len(archive["messages"]) < sum(len(refs) for p in archive["points"] for refs in p["contexts"].values())


def test_bundle_validation_and_budget(recorded):
    log, point, _ = recorded
    bundle = export_bundle(log.location, "test", point["id"], seconds=25, max_steps=20)
    assert bundle["config"]["time_limit"] - bundle["world"]["elapsed_seconds"] == 25
    with pytest.raises(ValueError, match="Patch fields"):
        export_bundle(log.location, "test", point["id"], patch={"unknown": 1})
    broken = deepcopy(bundle)
    broken["benchmark"] = "wrong"
    with pytest.raises(ValueError, match="benchmark"):
        validate_bundle(broken)
    broken = deepcopy(bundle)
    broken["selected"]["arguments"] = {}
    with pytest.raises(ValueError, match="disagrees"):
        validate_bundle(broken)


def test_branch_mid_batch_keeps_already_sent_message(recorded, tmp_path):
    log, _, graded = recorded
    point = next(p for p in points(log.samples[0]) if p["function"] == "submit_feedback")
    bundle = export_bundle(log.location, "test", point["id"], patch={
        "action": {"action": "submit_feedback", "message": "revised report"},
    })
    graded.clear()

    def respond(messages, tools, tool_choice, config):
        obs = observation(messages)
        return output(obs["agent"], obs["step"], [("finish", {})])

    branch = run_task(tmp_path / "mid-batch", respond, {"config": bundle["config"], "branch_bundle": bundle})
    state = branch.samples[0].store
    assert state["World:counts"]["dm"] == 1
    assert state["World:feedback"][-1]["message"] == "revised report"
    assert len(state["World:inboxes"]["prover-2"]) == 1
    assert not graded
    # A branch of this branch must retain peers that have not started again yet.
    first = branch.samples[0].metadata["swarm_checkpoints"]["points"][0]
    assert set(first["contexts"]) == set(bundle["contexts"])


def test_legacy_reconstruction_matches_saved_world(tmp_path, monkeypatch):
    import math_swarm.task as tasks
    original_emit = tasks.emit
    monkeypatch.setattr(tasks, "emit", lambda event, **kwargs: original_emit(event))

    def respond(messages, tools, tool_choice, config):
        obs = observation(messages)
        calls = {
            1: [("memory", {"command": "create", "path": "/memories/note", "file_text": "remember"})],
            2: [("post_intent", {"message": "hello", "tags": ["test"]})],
            3: [("submit_feedback", {"message": "report"})],
            4: [("finish", {})],
        }[obs["step"]]
        return output(obs["agent"], obs["step"], calls)

    log = run_task(tmp_path / "legacy-source", respond, {"config": {"agents": 1}})
    sample = log.samples[0]
    point = next(p for p in points(sample) if p["function"] == "finish")
    native = export_bundle(log.location, "test", point["id"])
    sample.metadata.pop("swarm_checkpoints")
    old = tmp_path / "legacy.eval"
    write_eval_log(log, old)
    legacy = export_bundle(old, "test", point["tool_event"])
    for key in ("board", "feedback", "scores", "closed", "credited", "counts", "inboxes"):
        assert legacy["world"][key] == native["world"][key]
    assert legacy["memories"] == native["memories"]


def test_view_conversion_preserves_evidence(recorded, tmp_path):
    log, _, _ = recorded
    for event in log.samples[0].events:
        if event.event == "span_begin" and event.type == "agent":
            event.type = "swarm_agent"
    original, converted = tmp_path / "old.eval", tmp_path / "converted.eval"
    write_eval_log(log, original)
    before = original.read_bytes()
    expected = read_eval_log(original, resolve_attachments=True)
    assert convert(original, converted) == 2
    for event in expected.samples[0].events:
        if event.event == "span_begin" and event.type == "swarm_agent":
            event.type = "agent"
    actual = read_eval_log(converted, resolve_attachments=True)
    assert expected.samples[0].model_dump() == actual.samples[0].model_dump()
    assert original.read_bytes() == before
    with pytest.raises(FileExistsError):
        convert(original, original)


def test_world_serialization_restores_sets_counters_and_agent_identity():
    async def check(*args):
        return Grade(True, None, "")
    swarm = Swarm(Config(agents=1), check, None, lambda _: None)
    a = swarm.agents["prover-1"]
    a.step = 4
    swarm.apply(a, {"action": "submit", "target": "complexity_zero", "source": "proof"}, Grade(True, None, ""))
    world = World(store=Store(), **json.loads(swarm.world.model_dump_json()))
    assert world.credited == {("prover-1", "complexity_zero")}
    assert world.counts["nonexistent"] == 0
    assert world.agents["prover-1"].step == 4
    assert world.agents["prover-1"] is world.agents["prover-1"]


def test_export_rejects_invalid_actions(recorded):
    log, point, _ = recorded
    for action in ({"action": "unknown"}, {"action": "submit"},
                   {"action": "finish", "unexpected": True}):
        with pytest.raises(ValueError, match="unavailable|Invalid replacement"):
            export_bundle(log.location, "test", point["id"], patch={"action": action})


def test_branch_discards_inflight_grading_and_does_not_restart_finished_peer(tmp_path, monkeypatch):
    grading = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()

    async def check(self, problem, source):
        grading.set()
        await release.wait()
        return Grade(True, None, "")

    monkeypatch.setattr(DockerGrader, "check", check)

    async def respond(messages, tools, tool_choice, config):
        obs = observation(messages)
        name, step = obs["agent"], obs["step"]
        if name == "prover-1" and step == 1:
            return output(name, step, [("submit", {"target": "complexity_zero", "source": "proof"})])
        if name == "prover-3":
            finished.set()
            return output(name, step, [("finish", {})])
        if name == "prover-2":
            await grading.wait()
            await finished.wait()
            if step == 1:
                return output(name, step, [("get_messages", {})])
            release.set()
        return output(name, step, [("finish", {})])

    log = run_task(tmp_path / "grading-source", respond, {"config": {"agents": 3}})
    point = next(p for p in points(log.samples[0]) if p["function"] == "get_messages")
    bundle = export_bundle(log.location, "test", point["id"])
    assert bundle["world"]["scores"] == {}
    assert bundle["world"]["closed"] == []
    assert bundle["world"]["agents"]["prover-3"]["status"] == "finished"
    assert any((m.get("error") or {}).get("type") == "cancelled"
               for m in bundle["contexts"]["prover-1"])

    async def no_grading(*args):
        raise AssertionError("Discarded in-flight proof was regraded")

    monkeypatch.setattr(DockerGrader, "check", no_grading)
    seen = set()

    def resume(messages, tools, tool_choice, config):
        obs = observation(messages)
        seen.add(obs["agent"])
        return output(obs["agent"], obs["step"], [("finish", {})])

    branch = run_task(tmp_path / "grading-branch", resume,
                      {"config": bundle["config"], "branch_bundle": bundle})
    assert seen == {"prover-1", "prover-2"}
    assert branch.samples[0].store["World:scores"] == {}
