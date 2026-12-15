"""Rule-registry completeness: every change kind the engine emits must have a rule.

`verdict()` raises for an unregistered kind (`RuleError`) instead of falling back to
`BP-Change-Neutral` / INFO.  A silent INFO fallback would drop a breaking finding from a
release gate, so the mapping between the engine's kinds and the registry is asserted here:
a kind typed wrong in `diff/engine.py` fails this test rather than reporting nothing.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from nodeset_linker.diff import PAPER, Severity, verdict
from nodeset_linker.diff.changes.common import _METADATA_RULES
from nodeset_linker.diff.rules import KNOWN_KINDS, rule_ids, table_rules
from nodeset_linker.utils.errors import RuleError

SRC = Path(__file__).parent.parent / "src" / "nodeset_linker" / "diff"
#: Every module that calls verdict(): the dispatcher, the release gate and the change modules.
EMITTERS = [
    SRC / "engine.py",
    SRC / "release.py",
    *sorted((SRC / "changes").glob("*.py")),
]

#: Kinds the engine passes as a variable (`verdict(kind)`) or builds from data.  They are
#: listed explicitly so the AST scan below does not have to infer them.
DYNAMIC_KINDS = (
    "display_name",
    "description",
    "documentation",
    "symbolic_name",
    "inverse_name",
    "renamed",
    "added",
    "removed",
    "changed",
    "is_abstract",
    "modelling_rule",
    "duplicate_member",
    "neutral",
)


def _literal_verdict_kinds() -> set[str]:
    """Kind strings passed to verdict() as literals, collected from the AST."""
    kinds: set[str] = set()
    for module in EMITTERS:
        tree = ast.parse(module.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "verdict":
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        kinds.add(arg.value)
                    elif isinstance(arg, ast.IfExp):
                        # verdict("cu_added" if conformance == "cu" else "profile_added")
                        for branch in (arg.body, arg.orelse):
                            if isinstance(branch, ast.Constant) and isinstance(branch.value, str):
                                kinds.add(branch.value)
    return kinds


def _emitted_kinds() -> set[str]:
    return set(DYNAMIC_KINDS) | set(_METADATA_RULES.values()) | _literal_verdict_kinds()


def test_every_emitted_kind_is_registered() -> None:
    missing = sorted(k for k in _emitted_kinds() if k not in KNOWN_KINDS)
    assert missing == [], f"kinds emitted by the diff layer with no rule: {missing}"


def test_registry_scans_are_not_empty() -> None:
    # Guards the scan itself: an emitter file that stopped calling verdict() would otherwise
    # make the completeness test pass vacuously.
    assert len(_literal_verdict_kinds()) > 20


def test_unknown_kind_fails_instead_of_reporting_info() -> None:
    with pytest.raises(RuleError) as excinfo:
        verdict("node_removedd")
    assert "node_removedd" in str(excinfo.value)


def test_neutral_is_an_explicit_entry_not_a_fallback() -> None:
    assert verdict("neutral").severity is Severity.INFO
    assert verdict("neutral").rule_id == "BP-Change-Neutral"


def test_registry_publishes_stable_rule_ids() -> None:
    ids = rule_ids()
    assert all(rule_id.startswith("BP-") for rule_id in ids)
    # The ids user-facing tooling (waivers, CI, docs) cites must stay addressable.
    for expected in (
        "BP-NodeClass-Immutable",
        "BP-Namespace-VersionDrift",
        "BP-Namespace-ModelVersionSyntax",
        "BP-Change-Neutral",
    ):
        assert expected in ids


def test_every_rule_is_grounded_in_the_paper() -> None:
    assert PAPER.startswith("OPC 11030")
    # The context-dispatched kinds resolve only with a RuleContext, so the table itself is
    # walked rather than calling verdict() without context.
    for rule in table_rules():
        assert rule.rationale, f"{rule.rule_id} has no rationale"
        assert rule.rule_id.startswith("BP-"), f"{rule.rule_id} has no stable slug"
        # Only the two generic member fallbacks are uncited; the specific member rules
        # (_MEMBER_RULES) carry the clause.
        if rule.severity is Severity.BREAKING and rule.clause is None:
            assert rule.rule_id in {"BP-Member-Removed", "BP-Member-Changed"}, (
                f"{rule.rule_id} cites no clause"
            )

