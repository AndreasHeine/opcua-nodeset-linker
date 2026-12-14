"""The exit-code policy, tested without Click.

`diff.release.gate()` is the contract a CI wrapper and the CLI share: which findings gate a
release and what code the run returns.  It is asserted here rather than through `TestCli` so
that changing the gate cannot be hidden behind terminal rendering.
"""

from __future__ import annotations

import pytest

from nodeset_linker.diff import (
    BreakingChange,
    NamespaceChange,
    ReleaseVerdict,
    RuleVerdict,
    SemanticDiff,
    Severity,
    gate,
)
from nodeset_linker.models.identifiers import ExpandedNodeId

NODE = ExpandedNodeId.parse("i=1")
UA_NS = "http://opcfoundation.org/UA/"


def breaking(waived: bool = False) -> RuleVerdict:
    return RuleVerdict(
        severity=Severity.BREAKING,
        rationale="A node was removed.",
        rule_id="BP-Node-Removed",
        waived=waived,
    )


def advisory(waived: bool = False) -> RuleVerdict:
    return RuleVerdict(
        severity=Severity.ADVISORY,
        rationale="The version claim drifted.",
        rule_id="BP-Namespace-VersionDrift",
        waived=waived,
    )


def node_finding(severity: Severity = Severity.BREAKING, waived: bool = False) -> BreakingChange:
    return BreakingChange(
        label="Pump",
        node_id=NODE,
        reason="removed",
        severity=severity,
        rule_id=(
            "BP-Node-Removed" if severity is Severity.BREAKING else "BP-Namespace-VersionDrift"
        ),
        waived=waived,
    )


def namespace(*verdicts: RuleVerdict) -> NamespaceChange:
    return NamespaceChange(
        alias="UA",
        uri=UA_NS,
        nodes=(10, 11),
        references=(4, 4),
        datatypes=(2, 2),
        verdicts=verdicts,
    )


def release(reusable: bool = True) -> ReleaseVerdict:
    return ReleaseVerdict(reusable=reusable, namespaces=(), recommendation="ok")


class TestStatusAndExitCode:
    def test_empty_diff_passes(self) -> None:
        outcome = gate(SemanticDiff(), fail_on_breaking=True)
        assert outcome.status == "PASSED"
        assert outcome.exit_code == 0
        assert outcome.reason is None
        assert outcome.blocked is False

    def test_breaking_without_the_flag_is_review_required_not_a_failure(self) -> None:
        diff = SemanticDiff(breaking=[node_finding()])
        outcome = gate(diff)
        assert outcome.status == "REVIEW REQUIRED"
        assert outcome.exit_code == 0

    def test_fail_on_breaking_gates_a_node_finding(self) -> None:
        diff = SemanticDiff(breaking=[node_finding()])
        outcome = gate(diff, fail_on_breaking=True)
        assert outcome.status == "BLOCKED"
        assert outcome.exit_code == 1
        assert "blocking breaking changes" in (outcome.reason or "")

    def test_fail_on_breaking_gates_a_namespace_finding(self) -> None:
        # A moved NamespaceUri belongs to the namespace, never to a node (§11.3).
        diff = SemanticDiff(namespaces=[namespace(breaking())])
        outcome = gate(diff, fail_on_breaking=True)
        assert outcome.exit_code == 1

    def test_advisory_never_fails_the_breaking_gate(self) -> None:
        diff = SemanticDiff(advisory=[node_finding(severity=Severity.ADVISORY)])
        outcome = gate(diff, fail_on_breaking=True)
        assert outcome.exit_code == 0
        assert outcome.status == "PASSED"

    def test_fail_on_advisory_gates_advisory_findings(self) -> None:
        diff = SemanticDiff(advisory=[node_finding(severity=Severity.ADVISORY)])
        outcome = gate(diff, fail_on_advisory=True)
        assert outcome.exit_code == 1
        assert "blocking advisory findings" in (outcome.reason or "")

    def test_advisory_namespace_finding_gates_only_the_advisory_flag(self) -> None:
        diff = SemanticDiff(namespaces=[namespace(advisory())])
        assert gate(diff, fail_on_breaking=True).exit_code == 0
        assert gate(diff, fail_on_advisory=True).exit_code == 1

    def test_a_waived_finding_stays_visible_but_stops_gating(self) -> None:
        diff = SemanticDiff(breaking=[node_finding(waived=True)])
        outcome = gate(diff, fail_on_breaking=True)
        assert outcome.exit_code == 0
        # WP 15: the report still carries the fact, so the status is not PASSED.
        assert outcome.status == "REVIEW REQUIRED"

    def test_a_waived_namespace_finding_stops_gating(self) -> None:
        diff = SemanticDiff(namespaces=[namespace(breaking(waived=True))])
        assert gate(diff, fail_on_breaking=True).exit_code == 0

    def test_non_reusable_release_verdict_always_gates(self) -> None:
        # §11.3: the release question is its own gate, independent of --fail-on-breaking.
        outcome = gate(SemanticDiff(), release(reusable=False))
        assert outcome.exit_code == 1
        assert outcome.status == "BLOCKED"
        assert "release verdict is not reusable" in (outcome.reason or "")

    def test_reusable_release_verdict_does_not_gate(self) -> None:
        assert gate(SemanticDiff(), release(reusable=True)).exit_code == 0


class TestExitCodeVariants:
    @pytest.mark.parametrize(
        ("diff", "release_verdict", "flag", "expected"),
        [
            (SemanticDiff(breaking=[node_finding()]), None, "fail_on_breaking", 3),
            (
                SemanticDiff(advisory=[node_finding(Severity.ADVISORY)]),
                None,
                "fail_on_advisory",
                4,
            ),
            (SemanticDiff(), release(reusable=False), None, 5),
        ],
    )
    def test_exit_codes_v2_distinguishes_the_gate(
        self,
        diff: SemanticDiff,
        release_verdict: ReleaseVerdict | None,
        flag: str | None,
        expected: int,
    ) -> None:
        if flag is None:
            outcome = gate(diff, release_verdict, exit_codes_v2=True)
        else:
            outcome = gate(diff, release_verdict, exit_codes_v2=True, **{flag: True})
        assert outcome.exit_code == expected
        assert outcome.blocked is True

    def test_v1_keeps_every_gate_at_one(self) -> None:
        codes = {
            gate(SemanticDiff(breaking=[node_finding()]), fail_on_breaking=True).exit_code,
            gate(SemanticDiff(advisory=[node_finding(Severity.ADVISORY)]), fail_on_advisory=True).exit_code,
            gate(SemanticDiff(), release(reusable=False)).exit_code,
        }
        assert codes == {1}

    def test_breaking_outweighs_advisory_and_release(self) -> None:
        diff = SemanticDiff(
            breaking=[node_finding()],
            advisory=[node_finding(Severity.ADVISORY)],
        )
        outcome = gate(
            diff,
            release(reusable=False),
            fail_on_breaking=True,
            fail_on_advisory=True,
            exit_codes_v2=True,
        )
        assert outcome.exit_code == 3

    def test_advisory_outweighs_a_release_verdict(self) -> None:
        diff = SemanticDiff(advisory=[node_finding(Severity.ADVISORY)])
        outcome = gate(
            diff, release(reusable=False), fail_on_advisory=True, exit_codes_v2=True
        )
        assert outcome.exit_code == 4
