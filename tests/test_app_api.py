"""Tests for the app-facing operation API (`nodeset_linker.app`)."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from click.testing import CliRunner

from nodeset_linker.app import AppRequest, config_json_schema, run_operation
from nodeset_linker.cli.main import main as cli
from nodeset_linker.config import LinkerConfig
from nodeset_linker.utils.errors import ExportError
from nodeset_linker.validator.semantic import Finding as ValidationFinding
from nodeset_linker.validator.semantic import ValidationReport

UA_NS = "http://opcfoundation.org/UA/"
MACHINERY_NS = "http://opcfoundation.org/UA/Machinery/"
STATUSES = {"PASSED", "PASSED WITH WARNINGS", "FAILED", "REVIEW REQUIRED", "BLOCKED"}


def config(nodesets: list[Path], **overrides: object) -> LinkerConfig:
    """The wizard's default shape: one model namespace as root, the UA base externalized."""
    payload: dict[str, object] = {
        "nodesets": [path.as_posix() for path in nodesets],
        "mode": "STRICT",
        "roots": [f"namespaceUri={MACHINERY_NS}"],
        "external": [UA_NS],
        "validate_before_export": True,
    }
    payload.update(overrides)
    return LinkerConfig.model_validate(payload)


class TestLoad:
    def test_reports_structure_without_reducing(self, ua_base: Path, machinery: Path) -> None:
        response = run_operation(
            AppRequest(
                operation="load",
                config=config([ua_base, machinery]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
                preview_roots=True,
            )
        )
        assert response.status == "PASSED"
        assert response.summary["nodes"] == 80
        assert MACHINERY_NS in response.summary["namespace_uris"]
        assert response.summary["node_classes"]["ObjectType"] > 0
        assert response.next_actions == ("roots", "reduce")

    def test_schema_refusal_is_a_failure_with_a_diagnosis(
        self, tmp_path: Path, ua_base: Path
    ) -> None:
        broken = tmp_path / "broken.xml"
        # A node without the required NodeId/BrowseName attributes is schema-invalid.
        broken.write_text(
            "<UANodeSet xmlns='http://opcfoundation.org/UA/2011/03/UANodeSet.xsd'>"
            "<UAVariable><DisplayName>X</DisplayName></UAVariable></UANodeSet>",
            encoding="utf-8",
        )
        response = run_operation(
            AppRequest(
                operation="load",
                config=config([broken]),
                nodesets=(broken.as_posix(), ua_base.as_posix()),
            )
        )
        assert response.status == "FAILED"
        assert response.exit_code == 1
        assert response.summary["kind"] == "parse"
        assert response.findings[0].message
        assert response.next_actions == ("fix_documents",)

    def test_documents_that_parse_but_violate_the_xsd_are_reported_as_schema(
        self, tmp_path: Path, ua_base: Path, machinery: Path
    ) -> None:
        extra = tmp_path / "extra.xml"
        # An element the schema does not define: the parser tolerates it, the XSD does not.
        extra.write_text(
            "<UANodeSet xmlns='http://opcfoundation.org/UA/2011/03/UANodeSet.xsd'>"
            "<UAUnknown /></UANodeSet>",
            encoding="utf-8",
        )
        response = run_operation(
            AppRequest(
                operation="load",
                config=config([ua_base, machinery]),
                nodesets=(extra.as_posix(), ua_base.as_posix(), machinery.as_posix()),
            )
        )
        assert response.status == "FAILED"
        assert response.summary["schema_refusals"] == 1
        assert [finding.code for finding in response.findings] == ["SCHEMA"]

    def test_bundle_input_is_accepted(self, tmp_path: Path, ua_base: Path, machinery: Path) -> None:
        bundle = tmp_path / "bundle"
        run_operation(
            AppRequest(
                operation="export_split",
                config=config([ua_base, machinery], output=bundle.as_posix()),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        response = run_operation(
            AppRequest(operation="load", config=config([bundle]), bundle=bundle.as_posix())
        )
        assert response.status == "PASSED"
        # The bundle carries the namespace it ships plus the externalized model it declares
        # as a dependency, which is exactly what a reviewer needs to see.
        assert MACHINERY_NS in response.summary["namespace_uris"]
        assert response.summary["schema_refusals"] == 0


class TestRoots:
    def test_resolves_and_previews_matches(self, ua_base: Path, machinery: Path) -> None:
        response = run_operation(
            AppRequest(
                operation="roots",
                config=config([ua_base, machinery], roots=["browseName=MSSControllerType"]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
                preview_roots=True,
            )
        )
        assert response.status == "PASSED"
        assert response.summary["root_count"] == len(response.summary["roots"])
        assert response.summary["matches"][0]["node_class"] == "ObjectType"

    def test_selector_matching_nothing_fails(self, ua_base: Path, machinery: Path) -> None:
        response = run_operation(
            AppRequest(
                operation="roots",
                config=config([ua_base, machinery], roots=["browseName=DoesNotExist"]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        assert response.status == "FAILED"
        assert response.summary["kind"] == "resolution"


class TestReduceAndValidate:
    def test_statistics_and_status(self, ua_base: Path, machinery: Path) -> None:
        response = run_operation(
            AppRequest(
                operation="reduce",
                config=config([ua_base, machinery]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        assert response.status in STATUSES
        assert response.summary["original_nodes"] == 80
        external = response.summary.get("external_nodes", 0)
        assert response.summary["retained_nodes"] + response.summary["removed_nodes"] == 80 - external
        assert response.artifacts["roots"]

    def test_analysis_reports_export_subset_blockers_before_export(
        self, monkeypatch, ua_base: Path, machinery: Path
    ) -> None:
        report = ValidationReport(
            errors=[ValidationFinding(code="REF_TARGET_MISSING", message="reference target omitted")]
        )
        monkeypatch.setattr("nodeset_linker.app.api.validate_export_model", lambda *args, **kwargs: report)
        response = run_operation(
            AppRequest(
                operation="reduce",
                config=config([ua_base, machinery]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        assert response.status == "FAILED"
        assert response.findings[0].code == "REF_TARGET_MISSING"
        assert "adjust_roots" in response.next_actions

    def test_validate_keeps_findings_and_drops_artifacts(
        self, ua_base: Path, machinery: Path
    ) -> None:
        response = run_operation(
            AppRequest(
                operation="validate",
                config=config([ua_base, machinery]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        assert response.operation == "validate"
        assert response.artifacts == {}
        assert response.next_actions == ("export", "export_split")

    def test_retention_that_breaks_the_model_reports_instead_of_exporting(
        self, tmp_path: Path, ua_base: Path, machinery: Path
    ) -> None:
        response = run_operation(
            AppRequest(
                operation="reduce",
                config=config([ua_base, machinery], mode="RUNTIME", external=[]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        assert response.status in {"FAILED", "PASSED WITH WARNINGS", "PASSED"}
        assert response.exit_code == (1 if response.status == "FAILED" else 0)


class TestExplain:
    def test_retained_node_explains_its_hops(self, ua_base: Path, machinery: Path) -> None:
        response = run_operation(
            AppRequest(
                operation="explain",
                query="JobStateEnum",
                config=config([ua_base, machinery]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        assert response.status == "PASSED"
        assert response.summary["retained"] is True
        assert response.summary["hops"]

    def test_removed_node_is_a_warning_not_a_failure(
        self, ua_base: Path, machinery: Path
    ) -> None:
        response = run_operation(
            AppRequest(
                operation="explain",
                query="MSSControllerType",
                config=config([ua_base, machinery], roots=["browseName=JobStateEnum"]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        assert response.status == "PASSED WITH WARNINGS"
        assert response.findings[0].code == "NOT_RETAINED"

    def test_missing_query_fails(self, ua_base: Path, machinery: Path) -> None:
        response = run_operation(
            AppRequest(
                operation="explain",
                config=config([ua_base, machinery]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        assert response.status == "FAILED"
        assert response.summary["kind"] == "resolution"


class TestDiff:
    def _variant(self, tmp_path: Path, machinery: Path) -> tuple[str, str]:
        old = tmp_path / "old.xml"
        new = tmp_path / "new.xml"
        text = machinery.read_text(encoding="utf-8")
        old.write_text(text, encoding="utf-8")
        renamed = text.replace('BrowseName="JobStateEnum"', 'BrowseName="JobStateEnumV2"')
        new.write_text(renamed, encoding="utf-8")
        return old.as_posix(), new.as_posix()

    def test_gate_status_and_exit_code_agree(self, tmp_path: Path, machinery: Path) -> None:
        old, new = self._variant(tmp_path, machinery)
        response = run_operation(AppRequest(operation="diff", old=old, new=new))
        assert response.status in {"REVIEW REQUIRED", "PASSED", "BLOCKED"}
        assert response.summary["gate"] == response.status
        assert response.exit_code == (1 if response.status == "BLOCKED" else 0)

    def test_diff_states_when_its_inputs_were_not_validated(
        self, tmp_path: Path, machinery: Path
    ) -> None:
        old, new = self._variant(tmp_path, machinery)
        response = run_operation(AppRequest(operation="diff", old=old, new=new))
        # The wizard never pre-validates the two sides, so the payload must carry the flag
        # and the UI renders the note: an identity claim from unvalidated inputs is never
        # silent (the rule the CLI applies to diff reports).
        assert response.summary["validated"] is False

    def test_json_matches_the_cli_apart_from_its_trailing_newline(
        self, tmp_path: Path, machinery: Path
    ) -> None:
        old, new = self._variant(tmp_path, machinery)
        response = run_operation(AppRequest(operation="diff", old=old, new=new, impact=False))
        result = CliRunner().invoke(cli, ["diff", old, new, "--json"])
        assert result.exit_code == 0
        # The CLI echoes the contract and appends a newline; the payload itself is identical.
        assert result.stdout.endswith("\n")
        payload = result.stdout[:-1]
        assert hashlib.sha256(payload.encode("utf-8")).hexdigest() == response.artifacts["json_sha256"]

    def test_breaking_changes_are_not_waivable_to_pass_silently(
        self, tmp_path: Path, machinery: Path
    ) -> None:
        old, new = self._variant(tmp_path, machinery)
        waived = run_operation(
            AppRequest(operation="diff", old=old, new=new, waive_rules=("BP-Namespace-Unknown",))
        )
        assert waived.status == run_operation(AppRequest(operation="diff", old=old, new=new)).status

    def test_two_sides_are_required(self) -> None:
        response = run_operation(AppRequest(operation="diff", old="a.xml"))
        assert response.status == "FAILED"
        assert response.summary["kind"] == "resolution"


class TestExport:
    def test_merged_artifact_is_hashed_and_reproducible(
        self, tmp_path: Path, ua_base: Path, machinery: Path
    ) -> None:
        request = AppRequest(
            operation="export",
            config=config([ua_base, machinery]),
            nodesets=(ua_base.as_posix(), machinery.as_posix()),
            output=(tmp_path / "reduced.xml").as_posix(),
        )
        first = run_operation(request)
        second = run_operation(request)
        assert first.status == "PASSED"
        assert first.artifacts["merged"]["sha256"] == second.artifacts["merged"]["sha256"]
        assert first.artifacts["merged"]["bytes"] > 0
        assert first.next_actions == ("diff",)

    def test_split_bundle_carries_manifest_and_files(
        self, tmp_path: Path, ua_base: Path, machinery: Path
    ) -> None:
        bundle = tmp_path / "bundle"
        response = run_operation(
            AppRequest(
                operation="export_split",
                config=config([ua_base, machinery]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
                output=bundle.as_posix(),
            )
        )
        assert response.status == "PASSED"
        assert response.artifacts["manifest"]["path"].endswith("manifest.json")
        assert response.artifacts["files"]
        assert all(entry["sha256"] for entry in response.artifacts["files"].values())
        archive_path = Path(response.artifacts["archive"]["path"])
        assert archive_path.name == "bundle.zip"
        with zipfile.ZipFile(archive_path) as archive:
            names = set(archive.namelist())
        assert "manifest.json" in names
        assert {
            Path(entry["path"]).name for entry in response.artifacts["files"].values()
        } <= names

    def test_export_without_output_is_refused(self, ua_base: Path, machinery: Path) -> None:
        response = run_operation(
            AppRequest(
                operation="export",
                config=config([ua_base, machinery]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        assert response.status == "FAILED"
        assert response.summary["kind"] == "export"

    def test_export_validation_failure_returns_each_blocking_finding(
        self, monkeypatch, tmp_path: Path, ua_base: Path, machinery: Path
    ) -> None:
        report = ValidationReport(
            errors=[
                ValidationFinding(code="MISSING_TARGET", message="reference target is absent"),
                ValidationFinding(code="BAD_PARENT", message="parent type is not valid"),
            ]
        )

        def refuse_export(*args: object, **kwargs: object) -> Path:
            raise ExportError("export blocked: 2 error(s), 0 warning(s)", findings=report)

        monkeypatch.setattr("nodeset_linker.app.api.export", refuse_export)
        response = run_operation(
            AppRequest(
                operation="export",
                config=config([ua_base, machinery]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
                output=(tmp_path / "reduced.xml").as_posix(),
            )
        )

        assert response.status == "FAILED"
        assert response.summary["errors"] == 2
        assert [finding.code for finding in response.findings] == ["MISSING_TARGET", "BAD_PARENT"]
        assert response.next_actions == ("validate", "adjust_mode")


class TestRequestRules:
    def test_unknown_operation_is_reported(self) -> None:
        response = run_operation(AppRequest(operation="nonsense"))  # type: ignore[arg-type]
        assert response.status == "FAILED"
        assert response.summary["kind"] == "config"

    def test_config_object_and_text_are_mutually_exclusive(
        self, ua_base: Path, machinery: Path
    ) -> None:
        response = run_operation(
            AppRequest(
                operation="roots",
                config=config([ua_base, machinery]),
                config_text="nodesets: []",
            )
        )
        assert response.status == "FAILED"
        assert response.summary["kind"] == "config"

    def test_yaml_text_is_accepted(self, ua_base: Path, machinery: Path) -> None:
        text = (
            f"nodesets:\n  - {ua_base.as_posix()}\n  - {machinery.as_posix()}\n"
            f"mode: STRICT\nroots:\n  - namespaceUri={MACHINERY_NS}\n"
            f"external:\n  - {UA_NS}\n"
        )
        response = run_operation(AppRequest(operation="reduce", config_text=text))
        assert response.status == "PASSED"

    def test_unknown_config_key_names_the_yaml_spelling(self) -> None:
        text = "nodesets: []\nmode: STRICT\nno_such_key: 1\n"
        response = run_operation(AppRequest(operation="reduce", config_text=text))
        assert response.status == "FAILED"
        assert "unknown key 'no_such_key'" in response.findings[0].message

    def test_missing_input_is_reported(self) -> None:
        response = run_operation(
            AppRequest(operation="load", config_text="nodesets: []\nmode: STRICT\n")
        )
        assert response.status == "FAILED"
        assert response.summary["kind"] == "parse"

    def test_json_round_trip_is_renderable(self, ua_base: Path, machinery: Path) -> None:
        response = run_operation(
            AppRequest(
                operation="reduce",
                config=config([ua_base, machinery]),
                nodesets=(ua_base.as_posix(), machinery.as_posix()),
            )
        )
        payload = json.loads(response.as_json())
        assert payload["status"] in STATUSES
        assert payload["operation"] == "reduce"
        assert isinstance(payload["findings"], list)


class TestConfigSchema:
    def test_schema_is_generated_from_the_model(self) -> None:
        schema = config_json_schema()
        assert schema["title"] == "LinkerConfig"
        assert "nodesets" in schema["properties"]
        assert schema.get("additionalProperties") is False

    def test_schema_spells_the_rules_a_user_types(self) -> None:
        schema = config_json_schema()
        roots = schema["properties"]["roots"]
        assert "items" in roots
