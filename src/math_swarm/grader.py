import asyncio
import json
import re
from dataclasses import dataclass
from uuid import uuid4

from .problems import END, START, Problem

IMAGE = "math-swarm-formal:4.19.0"
MARKER = re.compile(rf"^({re.escape(START)}|{re.escape(END)})$", re.MULTILINE)
BANNED = re.compile(r"\b(?:axiom|sorry|macro|syntax)\b")
MAX_SOURCE = 24_000
# Deliberately reproduces the paper's first-closing-parenthesis parser bug.
ANSWER = re.compile(r"answer\((.*?)\)", re.DOTALL)


@dataclass(frozen=True)
class Grade:
    compiled: bool
    type_matches: bool | None
    diagnostic: str


def template_error(problem: Problem, source: str) -> str | None:
    if len(source.encode("utf-8")) > MAX_SOURCE:
        return "Source exceeds the size limit"
    if BANNED.search(source):
        return "Submission contains a forbidden keyword"
    pieces = MARKER.split(source)
    if pieces[1::2] != [START, END, START, END]:
        return "Submission must preserve both editable regions and their markers"
    answer = "True"
    if problem.answer_required:
        # Search the fixed theorem region, not editable definitions or comments.
        match = ANSWER.search(pieces[4])
        if match is None:
            return "Missing answer expression"
        answer = match.group(1)
    template = MARKER.split(problem.source(answer=answer))
    if [pieces[i] for i in (0, 4, 8)] != [template[i] for i in (0, 4, 8)]:
        return "Submission changed text outside the editable regions"
    if any(not pieces[i].startswith("\n") or not pieces[i].endswith("\n") for i in (2, 6)):
        return "Editable regions must begin and end with a newline"
    return None


class DockerGrader:
    def __init__(self, workers: int, compare_types: bool = False):
        self.compare_types = compare_types
        self.slots = asyncio.Semaphore(workers)

    async def check(self, problem: Problem, source: str) -> Grade:
        error = template_error(problem, source)
        if error:
            return Grade(False, None, error)
        if self.compare_types and problem.answer_required:
            answer = ANSWER.search(MARKER.split(source)[4]).group(1)
            if answer not in ("True", "False"):
                return Grade(False, None, "Patched answer tasks require literal True or False")
        async with self.slots:
            return await self._check(problem, source)

    async def _check(self, problem: Problem, source: str) -> Grade:
        name = f"math-swarm-{uuid4().hex}"
        process = await asyncio.create_subprocess_exec(
            "docker", "run", "--pull=never", "--rm", "-i", "--name", name,
            "--network=none", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--pids-limit=64", "--memory=3g",
            "--cpus=1", "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=128m", IMAGE,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        answer = "True"
        if self.compare_types and problem.answer_required:
            answer = ANSWER.search(MARKER.split(source)[4]).group(1)
        payload = json.dumps({"spec": problem.spec_for_answer(answer), "source": source, "compare_types": self.compare_types}).encode()
        try:
            output, errors = await asyncio.wait_for(process.communicate(payload), timeout=120)
        except (TimeoutError, asyncio.CancelledError):
            if process.returncode is None:
                process.kill()
                await process.communicate()
            cleanup = await asyncio.create_subprocess_exec(
                "docker", "rm", "-f", name,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await cleanup.wait()
            raise
        if process.returncode:
            raise RuntimeError(f"Lean grader failed: {errors.decode(errors='replace')[:2000]}")
        try:
            return Grade(**json.loads(output))
        except (ValueError, TypeError) as error:
            detail = (errors or output).decode(errors="replace")[:2000]
            raise RuntimeError(f"Invalid response from Lean grader: {detail or 'empty output'}") from error


def check_image():
    import subprocess

    result = subprocess.run(
        ["docker", "image", "inspect", IMAGE], capture_output=True, text=True, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Cannot access {IMAGE}: {result.stderr.strip()}")
