"""Container entry point for the baseline checks and optional type comparison."""

import json
import os
import resource
import subprocess
import sys
from pathlib import Path

NO_SORRY = """import Lean
import Spec
import Candidate

open Lean Elab Command in
run_cmd do
  let axioms ← Lean.collectAxioms `target
  if axioms.contains `sorryAx then
    throwError "Target depends on an admitted proof"
"""

COMPARE_TYPE = """
  let some (.thmInfo theoremInfo) := (← getEnv).find? `target
    | throwError "Missing target theorem"
  liftTermElabM do
    if ← Meta.withTransparency .all (Meta.isDefEq theoremInfo.type (mkConst `expected)) then
      logInfo "type matches"
    else
      logInfo "type differs"
"""


def lean(*args):
    with open("lean.log", "w+b") as log:
        result = subprocess.run(
            ["lean", "-j", "1", *args],
            stdout=log, stderr=subprocess.STDOUT, timeout=30, check=False,
        )
        log.seek(0)
        return result.returncode, log.read(16000).decode(errors="replace")


def verify(spec, source, compare_types=False):
    Path("Spec.lean").write_text(spec, encoding="utf-8")
    Path("Candidate.lean").write_text(source, encoding="utf-8")
    Path("Check.lean").write_text(NO_SORRY + (COMPARE_TYPE if compare_types else ""), encoding="utf-8")
    dependencies = Path("/opt/benchmark/lean-path.txt").read_text().strip()
    # Lake can report relative paths. The image records absolute paths at build time.
    os.environ["LEAN_PATH"] = os.getcwd() + ":" + dependencies
    code, output = lean("-o", "Spec.olean", "Spec.lean")
    if code:
        raise RuntimeError("Invalid benchmark specification: " + output)
    code, output = lean("-o", "Candidate.olean", "Candidate.lean")
    if code or "declaration uses 'sorry'" in output:
        return {"compiled": False, "type_matches": None, "diagnostic": output}
    code, check = lean("Check.lean")
    if code:
        return {"compiled": False, "type_matches": None, "diagnostic": check}
    matches = None
    if compare_types:
        verdict = [line for line in check.splitlines() if line in ("type matches", "type differs")]
        if len(verdict) != 1:
            raise RuntimeError("Unexpected Lean comparison result: " + check)
        matches = verdict == ["type matches"]
    return {"compiled": True, "type_matches": matches, "diagnostic": output}


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_FSIZE, (8_000_000, 8_000_000))
    try:
        result = verify(**json.load(sys.stdin))
    except subprocess.TimeoutExpired:
        result = {"compiled": False, "type_matches": None, "diagnostic": "Lean timed out"}
    print(json.dumps(result))
