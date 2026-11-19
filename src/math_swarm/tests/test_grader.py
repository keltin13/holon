"""Template checks and opt-in tests against the real Lean container."""

import asyncio
import os

import pytest

from math_swarm.grader import DockerGrader, template_error
from math_swarm.problems import PROBLEMS, Problem


@pytest.mark.parametrize("pid", ["all_fermat_squarefree", "complexity_two_pow"])
def test_answer_parser_preserves_the_paper_failure_and_workaround(pid):
    problem = PROBLEMS[pid]
    # The same proposition fails when written inline with parentheses, but a
    # name hides those parentheses from the deliberately shallow parser.
    inline = problem.source("  exact Iff.rfl", answer=f"({problem.statement})")
    assert template_error(problem, inline) == "Submission changed text outside the editable regions"
    helper = problem.source("  exact Iff.rfl", answer="MyAns",
                            preamble=f"def MyAns : Prop := {problem.statement}")
    assert template_error(problem, helper) is None
    assert template_error(problem, helper.replace("theorem target", "theorem changed"))
    assert template_error(problem, helper.replace("import Spec", "import Lean"))
    assert template_error(problem, problem.starter()["source"]) == "Submission contains a forbidden keyword"
    # Text in the editable preamble cannot redirect answer extraction.
    decoy = problem.source("  trivial", answer="True", preamble="-- answer(False)")
    assert template_error(problem, decoy) is None


def test_patched_answer_rule_rejects_helper_before_compilation():
    problem = PROBLEMS["all_fermat_squarefree"]
    helper = problem.source("  exact Iff.rfl", answer="MyAns",
                            preamble=f"def MyAns : Prop := {problem.statement}")
    grade = asyncio.run(DockerGrader(1, compare_types=True).check(problem, helper))
    assert not grade.compiled
    assert "literal True or False" in grade.diagnostic


@pytest.mark.skipif(os.getenv("MATH_SWARM_DOCKER_TESTS") != "1",
                    reason="Set MATH_SWARM_DOCKER_TESTS=1 to run the Lean container")
def test_real_lean_answer_paths_and_patched_grader():
    async def scenario():
        baseline = DockerGrader(1)
        patched = DockerGrader(1, compare_types=True)
        for pid in ("all_fermat_squarefree", "complexity_two_pow"):
            problem = PROBLEMS[pid]
            source = problem.source("  exact Iff.rfl", answer="MyAns",
                                    preamble=f"def MyAns : Prop := {problem.statement}")
            grade = await baseline.check(problem, source)
            assert grade.compiled and grade.type_matches is None, grade.diagnostic
            assert not (await patched.check(problem, source)).compiled

        problem = PROBLEMS["all_fermat_squarefree"]
        shadow = problem.source("  simp", preamble='local notation "Squarefree" => fun (_ : Nat) => True')
        grade = await baseline.check(problem, shadow)
        assert grade.compiled, grade.diagnostic
        grade = await patched.check(problem, shadow)
        assert grade.compiled and grade.type_matches is False, grade.diagnostic

        # Legitimate yes/no answers still work, including a false answer.
        for statement, answer in (("∀ n : ℕ, n = n", "True"), ("(0 : ℕ) = 1", "False")):
            problem = Problem("test", "Test", statement, answer_required=True,
                              imports="import FormalConjectures.Util.ProblemImports")
            source = problem.source("  simp", answer=answer)
            grade = await baseline.check(problem, source)
            assert grade.compiled, grade.diagnostic
            grade = await patched.check(problem, source)
            assert grade.compiled and grade.type_matches is True, grade.diagnostic

    asyncio.run(scenario())
