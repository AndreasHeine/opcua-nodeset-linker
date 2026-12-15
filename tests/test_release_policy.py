"""The 1.0 readiness surface is text a consumer reads, so it is checked as text.

`SECURITY.md` and README "Release policy" are the contract a downstream CI pipeline and a
waiver file rely on; drift here is invisible to the test suite unless it is asserted.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SECURITY = REPO_ROOT / "SECURITY.md"
README = REPO_ROOT / "README.md"
CHANGELOG = REPO_ROOT / "CHANGELOG.md"
ALIGNMENT = REPO_ROOT / "docs" / "best-practices-alignment.md"
SEMANTIC_DIFF = REPO_ROOT / "docs" / "semantic-diff.md"


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class TestSecurityPolicy:
    def test_the_support_matrix_names_the_supported_versions(self) -> None:
        body = text(SECURITY)
        assert "## Supported versions" in body
        assert "0.6.0-alpha" in body
        assert "1.0.x" in body
        assert "Anything before `0.6.0-alpha`" in body
        assert "3.12" in body and "3.13" in body

    def test_the_threat_model_covers_the_input_path_and_the_verdict(self) -> None:
        body = text(SECURITY)
        for claim in (
            "Hardening bypass in the XML layer",
            "Memory exhaustion",
            "Silent data loss on export",
            "A gate that reports success on a blocking finding",
            "Path traversal through a bundle",
        ):
            assert claim in body, f"{claim} must be a named vulnerability class"
        assert "MAX_XML_BYTES" in body
        assert "resolve_entities" in body or "entity" in body.lower()

    def test_the_reporting_path_exists_and_is_marked_a_placeholder(self) -> None:
        """A contact is required for 1.0, and the placeholder must not pretend to be real."""
        body = text(SECURITY)
        assert "## Reporting" in body
        assert ".invalid" in body, "the address is a placeholder until 1.0"
        assert "security advisory" in body.lower()

    def test_the_hardening_claims_point_at_the_suites_that_prove_them(self) -> None:
        body = text(SECURITY)
        assert "tests/test_hostile_xml.py" in body
        assert "tests/test_streaming_parse.py" in body
        assert "tests/test_property_invariants.py" in body


class TestReleasePolicy:
    def test_rule_ids_are_frozen_and_removal_takes_a_major_release(self) -> None:
        body = text(README)
        assert "## Release policy" in body
        assert "Rule ids are the contract" in body
        assert "never renamed, re-spelled or removed in" in body
        assert "Retiring one takes a major release" in body

    def test_severity_is_the_only_part_that_moves(self) -> None:
        body = text(README)
        assert "**Severity is the part that can move.**" in body

    def test_exit_code_migration_is_planned_not_improvised(self) -> None:
        body = text(README)
        assert "is opt-in; it becomes the" in body
        assert "default in 1.0" in body
        assert "--exit-codes-v1" in body

    def test_json_keys_and_library_signatures_stay_additive(self) -> None:
        body = text(README)
        assert "**JSON keys are additive.**" in body
        assert "**Library API.**" in body

    def test_the_10_plan_lists_the_remaining_blocker(self) -> None:
        body = text(README)
        assert "### Plan for 1.0" in body
        assert "bundle-aware diff" in body
        assert "byte-for-byte" in body

    def test_the_changelog_announces_the_policy(self) -> None:
        assert "**Release policy**" in text(CHANGELOG)

    def test_the_alignment_page_links_the_policy_to_the_slug_contract(self) -> None:
        body = text(ALIGNMENT)
        assert "README.md#release-policy" in body
        assert "only a rule's *severity* may move" in body

    def test_the_gap_list_carries_the_10_blocker_and_the_exit_code_change(self) -> None:
        body = text(SEMANTIC_DIFF)
        assert "the remaining 1.0 blocker" in body
        assert "`--exit-codes-v2` becomes the default at 1.0" in body
        assert "../SECURITY.md" in body
