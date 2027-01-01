"""Library seams: model sources and the non-CLI diff API.

The CLI is a thin layer over the same contract the library exposes.  These tests assert that a
caller without Click gets *the same JSON* — same keys, same identifiers spelled as
``ExpandedNodeId.as_xml()``, same gate decision — so a CI job or a service does not have to
shell out to ``nodeset-linker`` to review a release.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from tests.conftest import MACHINERY, UA_BASE, Machinery_NS
from tests.test_diff import ADDED_TYPE, BASE, REMOVED_TYPE, write

from nodeset_linker.cli.main import main
from nodeset_linker.config.schema import LinkerConfig
from nodeset_linker.diff import SCHEMA_VERSION, Severity, diff_bundles
from nodeset_linker.diff.api import compare
from nodeset_linker.pipeline import LinkerPipeline
from nodeset_linker.ports import (
    BundleSource,
    InMemorySource,
    ModelSource,
    NodeSetSource,
    model_source,
)
from nodeset_linker.repository.model import build_model, load_nodesets


def manifest(bundle: Path, entries: list[str]) -> Path:
    """A split-export manifest naming the given namespace files."""
    bundle.mkdir(parents=True, exist_ok=True)
    manifest_path = bundle / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "export_mode": "split",
                "namespaces": [
                    {"namespace_uri": Machinery_NS, "output_file": name} for name in entries
                ],
            }
        ),
        encoding="utf-8",
    )
    return manifest_path


class TestModelSource:
    def test_node_set_source_merges_files(self) -> None:
        source = NodeSetSource([UA_BASE, MACHINERY], "two files")
        assert isinstance(source, ModelSource)
        assert source.load().node_count() == load_nodesets([UA_BASE, MACHINERY]).node_count()
        assert source.label == "two files"

    def test_bundle_source_reads_the_manifest(self, tmp_path: Path) -> None:
        bundle = tmp_path / "out"
        manifest(bundle, ["ns-a.xml", "ns-b.xml"])
        files = [
            write(tmp_path, "out/ns-a.xml", BASE),
            write(tmp_path, "out/ns-b.xml", BASE),
        ]
        source = BundleSource(bundle, "bundle")
        assert isinstance(source, ModelSource)
        assert [file.name for file in source.files()] == ["ns-a.xml", "ns-b.xml"]
        assert all(file.is_file() for file in files)
        # The two namespace files declare the same nodes, so the bundle merges to one model —
        # exactly what diffing a namespace-split export relies on.
        assert source.load().node_count() == load_nodesets([MACHINERY]).node_count()

    def test_in_memory_source_loads_without_reading(self) -> None:
        model = build_model([])
        source = InMemorySource(model, "memory")
        assert isinstance(source, ModelSource)
        assert source.load(tolerate_duplicates=True) is model

    def test_model_source_picks_bundle_or_files(self, tmp_path: Path) -> None:
        single = write(tmp_path, "one.xml", BASE)
        bundle = tmp_path / "bundle"
        manifest(bundle, ["ns.xml"])
        write(tmp_path, "bundle/ns.xml", BASE)
        assert isinstance(model_source(single), NodeSetSource)
        assert isinstance(model_source(bundle), BundleSource)
        assert isinstance(model_source(bundle / "manifest.json"), BundleSource)

    def test_pipeline_takes_a_source_instead_of_reading_paths(self) -> None:
        config = LinkerConfig(
            nodesets=[str(UA_BASE), str(MACHINERY)],
            roots=["browseName=MSSControllerInstance"],
        )  # type: ignore[arg-type]
        memory = InMemorySource(load_nodesets([UA_BASE, MACHINERY]), "memory")
        result = LinkerPipeline(config, memory).analyze()
        assert result.model is memory.model
        assert result.validation is not None and result.validation.ok
        assert result.retained


class TestDiffBundles:
    def test_library_payload_matches_the_cli_json(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE)
        new = write(tmp_path, "new.xml", BASE.replace("Machinery", "Machinery2"))
        cli = CliRunner().invoke(main, ["diff", str(old), str(new), "--json"])
        assert cli.exit_code == 0
        assert json.loads(cli.output) == diff_bundles(old, new)
        assert diff_bundles(old, new)["schema_version"] == SCHEMA_VERSION

    def test_library_payload_matches_the_cli_json_with_impact_and_acceptance(
        self, tmp_path: Path
    ) -> None:
        old = write(tmp_path, "old.xml", BASE.replace("</UANodeSet>", REMOVED_TYPE + "</UANodeSet>"))
        new = write(tmp_path, "new.xml", BASE)
        cli = CliRunner().invoke(
            main,
            ["diff", str(old), str(new), "--json", "--impact", "--accept-breaking"],
        )
        assert cli.exit_code == 0
        payload = diff_bundles(old, new, impact=True, accept_breaking=True)
        assert json.loads(cli.output) == payload
        assert payload["waivers"]["accepted_breaking"] is True
        assert payload["breaking_changes"][0]["waived"] is True

    def test_summary_only_keeps_only_header_and_counts(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE)
        new = write(tmp_path, "new.xml", BASE.replace("</UANodeSet>", ADDED_TYPE + "</UANodeSet>"))
        payload = diff_bundles(old, new, summary_only=True)
        assert set(payload) == {"schema_version", "old", "new", "paper", "validated", "summary"}
        assert payload["summary"]["added_nodes"] == 1

    def test_identifiers_are_spelled_as_xml_and_labels_are_humans(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE)
        new = write(tmp_path, "new.xml", BASE.replace("</UANodeSet>", ADDED_TYPE + "</UANodeSet>"))
        payload = diff_bundles(old, new, impact=True)
        entry = payload["added_nodes"][0]
        assert entry["node_id"].startswith("nsu=")
        assert entry["label"] == "MachineHealthType"
        assert "\x1f" not in json.dumps(payload)  # the internal identity key never leaks

    def test_in_memory_sources_compare_without_touching_files(self) -> None:
        model = load_nodesets([MACHINERY])
        payload = diff_bundles(InMemorySource(model, "old"), InMemorySource(model, "new"))
        assert payload["old"] == "old"
        assert payload["new"] == "new"
        assert payload["summary"]["identical"] is True

    def test_scoping_filters_work_without_click(self) -> None:
        payload = diff_bundles(MACHINERY, UA_BASE, include_namespaces=("Machinery",))
        assert [change["uri"] for change in payload["namespace_changes"]] == [Machinery_NS]

    def test_an_unmatched_include_filter_fails_instead_of_reporting_nothing(self) -> None:
        with pytest.raises(Exception, match="matches no namespace"):
            diff_bundles(MACHINERY, UA_BASE, include_namespaces=("NoSuchNamespace",))

    def test_a_stray_exclude_filter_is_reported_not_failed(self) -> None:
        report = compare(MACHINERY, UA_BASE, exclude_namespaces=("NoSuchNamespace",))
        assert report.unmatched_exclude_namespaces == ("NoSuchNamespace",)
        assert report.gate().exit_code == 0

    def test_gate_decision_matches_the_cli_exit_code(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE.replace("</UANodeSet>", REMOVED_TYPE + "</UANodeSet>"))
        new = write(tmp_path, "new.xml", BASE)
        report = compare(old, new)
        breaking = [
            finding
            for finding in report.payload()["breaking_changes"]
            if finding["severity"] == Severity.BREAKING.value
        ]
        assert breaking
        outcome = report.gate(fail_on_breaking=True)
        assert outcome.exit_code == 1
        assert "breaking" in outcome.reason.lower()
        cli = CliRunner().invoke(
            main, ["diff", str(old), str(new), "--json", "--fail-on-breaking"]
        )
        assert cli.exit_code == 1

    def test_release_verdict_is_available_without_click(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE)
        new = write(tmp_path, "new.xml", BASE.replace("Machinery", "Machinery2"))
        report = compare(old, new, show_release=True)
        payload = report.payload()
        assert payload["release"]["namespaces"][0]["uri"] == Machinery_NS
        cli = CliRunner().invoke(
            main, ["diff", str(old), str(new), "--json", "--release-verdict"]
        )
        assert json.loads(cli.output) == payload

    def test_a_bundle_side_is_compared_through_its_manifest(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE)
        bundle = tmp_path / "new"
        manifest(bundle, ["ns.xml"])
        write(tmp_path, "new/ns.xml", BASE.replace("Machinery", "Machinery2"))
        payload = diff_bundles(old, bundle)
        assert payload["summary"]["breaking_changes"] >= 1
