"""The requirement matrix must list every Finding code the validator emits.

`docs/requirement-matrix.md` is the Phase-3 traceability deliverable
(clause -> diagnostic -> test).  A new validator code that is not added to
the matrix breaks traceability silently, so this gate extracts every
Finding code from `src/nodeset_linker/validator/` via AST and requires it
to appear in the document.  The extraction mirrors the shapes the validator
uses: a literal code, a conditional choice between two literals, a Finding
stored in a local and re-appended or re-wrapped through `.code`, and the
`self._finding` helper in `validator/instances.py`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR_DIR = REPO_ROOT / "src" / "nodeset_linker" / "validator"
MATRIX_DOC = REPO_ROOT / "docs" / "requirement-matrix.md"

BUCKETS = frozenset({"errors", "warnings", "indeterminate"})


def _codes_of(arg: ast.expr, local_codes: dict[str, str]) -> list[str]:
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return [arg.value]
    if isinstance(arg, ast.IfExp):
        return [*(_codes_of(arg.body, local_codes)), *(_codes_of(arg.orelse, local_codes))]
    if (
        isinstance(arg, ast.Attribute)
        and arg.attr == "code"
        and isinstance(arg.value, ast.Name)
    ):
        code = local_codes.get(arg.value.id)
        return [code] if code is not None else []
    return []


def emitted_codes(tree: ast.Module) -> set[str]:
    """Every Finding code emitted anywhere in one module."""
    codes: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        local_codes: dict[str, str] = {}
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assign) and len(sub.targets) == 1:
                target = sub.targets[0]
                value = sub.value
                if (
                    isinstance(target, ast.Name)
                    and isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                    and value.func.id == "Finding"
                    and value.args
                ):
                    for code in _codes_of(value.args[0], local_codes):
                        local_codes[target.id] = code
                continue
            if not isinstance(sub, ast.Call):
                continue
            func = sub.func
            if not isinstance(func, ast.Attribute):
                continue
            if func.attr == "_finding" and sub.args:
                # validator/instances.py: self._finding(code, ..., error=bool)
                codes.update(_codes_of(sub.args[0], local_codes))
                continue
            if func.attr != "append" or not (
                isinstance(func.value, ast.Attribute) and func.value.attr in BUCKETS
            ):
                continue
            if not sub.args:
                continue
            arg = sub.args[0]
            if isinstance(arg, ast.Name):
                code = local_codes.get(arg.id)
                if code is not None:
                    codes.add(code)
                continue
            if not (
                isinstance(arg, ast.Call)
                and isinstance(arg.func, ast.Name)
                and arg.func.id == "Finding"
                and arg.args
            ):
                continue
            codes.update(_codes_of(arg.args[0], local_codes))
    return codes


class TestRequirementMatrixIsFresh:
    def test_every_emitted_finding_code_is_listed_in_the_matrix(self) -> None:
        document = MATRIX_DOC.read_text(encoding="utf-8")
        documented = set(re.findall(r"[A-Z][A-Z0-9_]{3,}", document))
        missing = sorted(
            code
            for path in sorted(VALIDATOR_DIR.glob("*.py"))
            for code in emitted_codes(ast.parse(path.read_text(encoding="utf-8")))
            if code not in documented
        )
        assert missing == [], (
            "docs/requirement-matrix.md does not list these validator codes: "
            + ", ".join(missing)
        )

    def test_the_matrix_documents_a_nontrivial_code_inventory(self) -> None:
        # Guards against the document degenerating (e.g. an empty table)
        # while the subset gate above would still pass vacuously.
        document = MATRIX_DOC.read_text(encoding="utf-8")
        documented = set(re.findall(r"[A-Z][A-Z0-9_]{3,}", document))
        emitted: set[str] = set()
        for path in sorted(VALIDATOR_DIR.glob("*.py")):
            emitted |= emitted_codes(ast.parse(path.read_text(encoding="utf-8")))
        assert len(emitted) > 100, f"unexpectedly few codes extracted: {len(emitted)}"
        assert emitted <= documented