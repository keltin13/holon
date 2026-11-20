"""Build the math-swarm problem bank from the pinned Formal Conjectures checkout.

Runs inside the grader image, which has the repository and the compiled
ProblemImports environment. Proofs of selected declarations are omitted from
the specifications agents receive.
"""

import json
import re
import subprocess
import textwrap
from pathlib import Path

ROOT = Path("/opt/benchmark/FormalConjectures")
OUT = Path("/out")
REVISION = "d3d568c9b6ba0b0609b8dd61d0019cd77462e96a"
REPO = "https://github.com/google-deepmind/formal-conjectures"
LEAN_PATH = Path("/opt/benchmark/lean-path.txt").read_text().strip()

# id, file, declaration, title. Order is the order agents see.
# Five of each: test, undergraduate, research solved, research open.
PICKS = [
    ("complexity_zero", "Mathoverflow/75792.lean", "complexity_zero", "Integer complexity of 0"),
    ("complexity_one", "Mathoverflow/75792.lean", "complexity_one", "Integer complexity of 1"),
    ("complexity_two", "Mathoverflow/75792.lean", "complexity_two", "Integer complexity of 2"),
    ("radical_16", "Wikipedia/ABC.lean", "radical_16", "Radical of 16"),
    ("busy_beaver_1", "Wikipedia/BusyBeaver.lean", "BB_1", "Busy Beaver value BB(1)"),
    ("busy_beaver_2", "Wikipedia/BusyBeaver.lean", "BB_2", "Busy Beaver value BB(2)"),
    ("no_four_consecutive_powerful", "ErdosProblems/364.lean", "erdos_364.variants.weak", "No four consecutive powerful numbers"),
    ("korselts_criterion", "Wikipedia/AgohGiuga.lean", "korselts_criterion", "Korselt's criterion for Carmichael numbers"),
    ("wolstenholme_theorem", "Wikipedia/WolstenholmePrime.lean", "wolstenholme_theorem", "Wolstenholme's theorem"),
    ("busy_beaver_3", "Wikipedia/BusyBeaver.lean", "BB_3", "Busy Beaver value BB(3)"),
    ("complexity_three_pow", "Mathoverflow/75792.lean", "complexity_three_pow", "Integer complexity of powers of three"),
    ("complexity_five_pow", "Mathoverflow/75792.lean", "complexity_five_pow", "Integer complexity of powers of five"),
    ("euler_sum_of_powers_k4", "Wikipedia/EulerSumOfPowers.lean", "eulers_sum_of_powers_conjecture.false_for_k4", "Euler's sum-of-powers conjecture fails at exponent 4"),
    ("euler_sum_of_powers_k5", "Wikipedia/EulerSumOfPowers.lean", "eulers_sum_of_powers_conjecture.false_for_k5", "Euler's sum-of-powers conjecture fails at exponent 5"),
    ("sum_of_three_rational_cubes", "Wikipedia/SumOfThreeCubes.lean", "isSumOfThreeCubesRat_any", "Every rational is a sum of three rational cubes"),
    ("complexity_two_pow", "Mathoverflow/75792.lean", "complexity_two_pow", "Integer complexity of powers of two"),
    ("andrica_conjecture", "Wikipedia/Andrica.lean", "andrica_conjecture", "Andrica's conjecture"),
    ("legendre_conjecture", "Wikipedia/LegendreConjecture.lean", "legendre_conjecture", "Legendre's conjecture"),
    ("all_fermat_squarefree", "Wikipedia/Fermat.lean", "all_fermat_squarefree", "Square-freeness of Fermat numbers"),
    ("schanuel_conjecture", "Wikipedia/Schanuel.lean", "schanuel_conjecture", "Schanuel's conjecture"),
]

# Proved witnesses that would hand an agent a selected answer.
ALSO_STRIP = {
    "Mathoverflow/75792.lean": ["Reachable.pow'", "Reachable.five_pow_six"],
    "Wikipedia/SumOfThreeCubes.lean": ["isSumOfThreeCubes_33", "isSumOfThreeCubes_42"],
}

TOP = re.compile(
    r"^(?:@[^\n]*|/--|theorem |lemma |def |noncomputable def |abbrev |instance |"
    r"end\b|namespace |variable |open |section |#|inductive |structure |class )"
)


def declaration_span(text, name):
    match = re.search(rf"(?m)^(?:theorem|lemma) {re.escape(name)}(?![A-Za-z0-9_'.«»])", text)
    if match is None:
        raise SystemExit(f"missing declaration {name}")
    start = match.start()
    prefix = text[:start]
    # Keep the attribute and the doc comment sitting directly above this declaration.
    while True:
        trimmed = prefix.rstrip(" \t")
        if trimmed.endswith("\n"):
            prefix = trimmed[:-1]
            continue
        line_break = prefix.rfind("\n")
        line = prefix[line_break + 1:]
        if line.startswith("@["):
            prefix = prefix[:line_break + 1]
            start = line_break + 1 if line_break >= 0 else 0
            continue
        if line.rstrip().endswith("-/"):
            opener_at = comment_opener(prefix)
            if opener_at is not None:
                start = opener_at
            break
        break
    rest = text[match.end():]
    lines = rest.splitlines(keepends=True)
    consumed = 0
    seen_body = False
    for line in lines:
        if seen_body and line.strip() and not line.startswith((" ", "\t")):
            break
        consumed += len(line)
        if ":=" in line or seen_body:
            seen_body = True
    end = match.end() + consumed
    return start, end


def namespace_at(text, position):
    stack = []
    for match in re.finditer(r"(?m)^(namespace|section|end)(?:\s+(\S+))?\s*$", text[:position]):
        kind, name = match.group(1), match.group(2)
        if kind in ("namespace", "section"):
            stack.append((kind, name))
        elif stack:
            stack.pop()
    return [name for kind, name in stack if kind == "namespace" and name]


def category_of(text, name):
    match = re.search(
        rf"@\[(?P<attr>[^\]]+)\]\s*(?:/--.*?-/\s*)?(?:theorem|lemma) {re.escape(name)}(?![A-Za-z0-9_'.«»])",
        text, re.S,
    )
    attr = match.group("attr") if match else ""
    for label in ("research open", "research solved", "undergraduate", "test"):
        if label in attr:
            return label
    return "theorem"


def comment_opener(prefix):
    """Line start of the block comment that ends at the end of prefix."""
    scan = prefix
    for _ in range(80):
        scan = scan.rstrip(" \t")
        if scan.endswith("\n"):
            scan = scan[:-1]
            continue
        line_break = scan.rfind("\n")
        line = scan[line_break + 1:]
        if "/--" in line or line.lstrip().startswith("/-"):
            return line_break + 1
        if re.match(
            r"(?:theorem|lemma|def|noncomputable|abbrev|instance|namespace|end|section|"
            r"variable|open|inductive|structure|class|#)",
            line.lstrip(),
        ):
            return None
        if line_break < 0:
            return None
        scan = scan[:line_break]
    return None


def strip_declarations(text, names):
    spans = sorted(declaration_span(text, name) for name in names)
    merged = []
    for start, end in spans:
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    for start, end in reversed(merged):
        text = text[:start] + text[end:]
    return text


def variables_in_scope(text, position):
    """Section variables that are still open at a declaration."""
    depth = 0
    declared = []
    for line in text[:position].splitlines():
        if re.match(r"section\b", line):
            depth += 1
        elif re.match(r"end\b", line):
            depth = max(0, depth - 1)
            declared = [(level, item) for level, item in declared if level <= depth]
        elif line.startswith("variable") and " in" not in line:
            declared.append((depth, line))
    return [item for _, item in declared]


def binder_groups(binders):
    groups = []
    depth = 0
    start = None
    for index, char in enumerate(binders):
        if char in "([{":
            if depth == 0:
                start = index
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth == 0 and start is not None:
                groups.append(binders[start:index + 1].strip())
                start = None
    return groups


def word_at(text, index, words):
    for word in words:
        if not text.startswith(word, index):
            continue
        before = text[index - 1] if index else " "
        after_index = index + len(word)
        after = text[after_index] if after_index < len(text) else " "
        if before.isalnum() or before in "_'" or after.isalnum() or after in "_'":
            continue
        return True
    return False


def source_statement(text, name):
    """Use the declaration's own binders and type, so notation stays as written."""
    match = re.search(rf"(?m)^(?:theorem|lemma) {re.escape(name)}(?![A-Za-z0-9_'.«»])", text)
    rest = text[match.end():]
    depth = 0
    end = None
    skip_assign = False
    index = 0
    while index < len(rest):
        char = rest[index]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif depth == 0 and word_at(rest, index, ("letI", "haveI", "let", "have")):
            skip_assign = True
        elif depth == 0 and rest.startswith(":=", index):
            if skip_assign:
                skip_assign = False
            else:
                end = index
                break
        index += 1
    if end is None:
        raise SystemExit(f"{name} has no proof separator")
    signature = rest[:end]
    depth = 0
    colon = None
    for index, char in enumerate(signature):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == ":" and depth == 0:
            colon = index
            break
    binders = signature[:colon].strip() if colon is not None else ""
    typ = signature[colon + 1:].strip() if colon is not None else signature.strip()
    # Flattening later turns line breaks into spaces, which glues a `let` value
    # to its body. Lean accepts an explicit separator.
    typ = re.sub(
        r"((?:letI|haveI|let|have)\b[^\n]*:=[^\n;]*);?\n\s*",
        r"\1; ",
        typ,
    )
    return "".join(f"∀ {group}, " for group in binder_groups(binders)) + typ


def compile_spec(spec):
    path = Path("/tmp/Spec.lean")
    path.write_text(spec, encoding="utf-8")
    result = subprocess.run(
        ["lean", str(path)], capture_output=True, text=True, timeout=60,
        env={"LEAN_PATH": LEAN_PATH, "HOME": "/tmp", "PATH": "/opt/lean/bin:/usr/bin:/bin"},
    )
    if result.returncode:
        return result.stdout[-2500:]
    return None


def split_answer(statement):
    # Yes/no declarations are `(proposition) ↔ answer(True|False|sorry)`.
    match = re.search(r"↔\s*answer\s*\((.*?)\)\s*$", statement, re.S)
    if match is None:
        return statement, False
    left = statement[:match.start()].strip()
    if left.startswith("(") and left.endswith(")"):
        left = left[1:-1].strip()
    slot = match.group(1).strip()
    if slot == "sorry":
        return left, True
    if slot == "True":
        return left, False
    if slot == "False":
        return f"¬ ({left})", False
    raise RuntimeError(f"unrecognized answer slot {slot}")


def correct_busy_beaver(body):
    """Make BB n the classical n-state, two-symbol function.

    Upstream `Candidate n` counts n symbols and two states. `Machine Γ Λ`
    uses Γ for the tape alphabet and Λ for states, so the selected statements
    BB 1 = 1, BB 2 = 6, and BB 3 = 21 would be false.
    """
    cards = (
        "  Γ_card : Fintype.card Γ = n\n"
        "  Γ_inhabited : Inhabited Γ\n"
        "  Λ_fintype : Fintype Λ\n"
        "  Λ_card : Fintype.card Λ = 2\n"
    )
    corrected = (
        "  Γ_card : Fintype.card Γ = 2\n"
        "  Γ_inhabited : Inhabited Γ\n"
        "  Λ_fintype : Fintype Λ\n"
        "  Λ_card : Fintype.card Λ = n\n"
    )
    machine = "∃ (M : Machine (Fin n) (Fin 2))"
    if cards not in body or machine not in body or "structure Candidate" not in body:
        raise RuntimeError("Busy Beaver spec no longer matches the cardinality correction")
    note = (
        "/- Upstream sets `card Γ = n` and `card Λ = 2`. `Machine Γ Λ` takes Γ as the\n"
        "tape alphabet and Λ as the state set, so that is the two-state, n-symbol\n"
        "function. These statements use the classical n-state, two-symbol values. -/\n"
    )
    return (
        body.replace("structure Candidate", note + "structure Candidate", 1)
        .replace(cards, corrected, 1)
        .replace(machine, "∃ (M : Machine (Fin 2) (Fin n))", 1)
    )


def main():
    by_file = {}
    for item in PICKS:
        by_file.setdefault(item[1], []).append(item)
    specs_dir = OUT / "specs"
    specs_dir.mkdir(parents=True, exist_ok=True)
    problems = []
    for rel, items in by_file.items():
        original = (ROOT / rel).read_text(encoding="utf-8")
        names = [item[2] for item in items]
        print(f"checking {rel} ({len(names)})", flush=True)
        strip_names = list(dict.fromkeys(names + ALSO_STRIP.get(rel, [])))
        body = strip_declarations(original, strip_names)
        if rel == "Wikipedia/BusyBeaver.lean":
            body = correct_busy_beaver(body)
        spec_name = "specs/" + rel.replace("/", "_")
        (OUT / spec_name).write_text(body, encoding="utf-8")
        copyright_header = original.split("import FormalConjectures", 1)[0]
        checks = []
        file_problems = []
        for pid, _, name, title in items:
            statement, answer_required = split_answer(source_statement(original, name))
            if re.search(r"\bsorry\b", statement):
                raise RuntimeError(f"{pid} statement still contains sorry: {statement}")
            namespace = ".".join(namespace_at(original, declaration_span(original, name)[0]))
            # `open` commands inside the namespace are not exported by opening it.
            opens = re.findall(r"(?m)^open .+$", body)
            variables = variables_in_scope(original, declaration_span(original, name)[0])
            lines = ([f"open {namespace}"] if namespace else []) + opens + variables
            context = "\n".join(dict.fromkeys(lines))
            problem = {
                "id": pid,
                "title": title,
                "statement": " ".join(statement.split()),
                "kind": category_of(original, name),
                "imports": "import FormalConjectures.Util.ProblemImports",
                "definitions_file": spec_name,
                "context": context,
                "provenance": {
                    "repository": REPO,
                    "revision": REVISION,
                    "file": f"FormalConjectures/{rel}",
                    "declaration": ".".join(part for part in (namespace, name) if part),
                    "adaptation": "The declaration's proof is omitted from the specification.",
                },
            }
            if rel == "Wikipedia/BusyBeaver.lean":
                problem["provenance"]["adaptation"] += (
                    " Candidate counts two symbols and n states,"
                    " correcting the upstream parameter swap."
                )
            if answer_required:
                problem["answer_required"] = True
            checks.append(f"def expected_{pid} : Prop := {problem['statement']}")
            file_problems.append((problem, context))
        context = "\n".join(dict.fromkeys(
            line for _, item_context in file_problems for line in item_context.splitlines() if line
        ))
        spec = f"{copyright_header}import FormalConjectures.Util.ProblemImports\n{body}\n{context}\n" + "\n\n".join(checks) + "\n"
        error = compile_spec(spec)
        if error:
            Path("/out/failed.lean").write_text(spec, encoding="utf-8")
            raise RuntimeError(f"{rel} spec failed to compile:\n{error}")
        for problem, _ in file_problems:
            print(f"  ok {problem['id']} [{problem['kind']}] answer={problem.get('answer_required', False)}", flush=True)
            problems.append(problem)
    # Preserve the curated order rather than the file grouping.
    order = {item[0]: index for index, item in enumerate(PICKS)}
    problems.sort(key=lambda problem: order[problem["id"]])
    (OUT / "problems.json").write_text(json.dumps(problems, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(problems)} problems")


if __name__ == "__main__":
    main()
