import json
from pathlib import Path
from dataclasses import dataclass, field

START = "-- EDITABLE START"
END = "-- EDITABLE END"


@dataclass(frozen=True)
class Problem:
    id: str
    title: str
    statement: str
    definitions: str = ""
    kind: str = "theorem"
    imports: str = "import Lean"
    context: str = ""
    provenance: dict = field(default_factory=dict)
    answer_required: bool = False

    @property
    def spec(self):
        return self.spec_for_answer("True")

    def spec_for_answer(self, answer):
        statement = f"({self.statement}) ↔ {answer}" if self.answer_required else self.statement
        return f"{COPYRIGHT}{self.imports}\n{self.definitions}\n{self.context}\ndef expected : Prop := {statement}\n"

    def source(self, proof="  -- Insert proof here", *, preamble="", answer="True"):
        statement = f"({self.statement}) ↔ answer({answer})" if self.answer_required else self.statement
        return (
            f"{COPYRIGHT}import Spec\n{self.context}\n\n{START}\n{preamble}\n{END}\n\n"
            f"theorem target : {statement} := by\n{START}\n{proof}\n{END}\n"
        )

    def starter(self):
        return {"source": self.source(answer="sorry"), "spec": self.spec,
                "answer_required": self.answer_required}


BENCHMARK = Path(__file__).resolve().parent / "benchmark"
COPYRIGHT = (BENCHMARK / "catalan.upstream.lean").read_text(encoding="utf-8").split(
    "import FormalConjectures", 1
)[0]


def load_problems():
    problems = {}
    for row in json.loads((BENCHMARK / "problems.json").read_text(encoding="utf-8")):
        definitions_file = row.pop("definitions_file")
        definitions = (BENCHMARK / definitions_file).read_text(encoding="utf-8") if definitions_file else ""
        problem = Problem(**row, definitions=definitions)
        problems[problem.id] = problem
    return problems


PROBLEMS = load_problems()
