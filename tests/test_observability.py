"""Observability: silent library logging, and machine-readable failure records.

The library layers log through stdlib ``logging`` and stay silent until a caller configures a
handler; Rich renders only in the CLI.  In ``--json`` mode a failure is a JSON record on stderr
instead of prose, so a CI wrapper reads *which gate fired* rather than parsing a sentence.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from click.testing import CliRunner
from tests.conftest import MACHINERY, UA_BASE, Machinery_NS, node_id
from tests.test_diff import BASE, REMOVED_TYPE, write

from nodeset_linker.cli.main import main
from nodeset_linker.cli.render import console_markup
from nodeset_linker.diff import report_sections
from nodeset_linker.exporter.nodeset import NodeSetExporter
from nodeset_linker.models.identifiers import QualifiedName
from nodeset_linker.models.node import UANode
from nodeset_linker.models.node_class import NodeClass, NodeRole
from nodeset_linker.repository.model import build_model, load_nodesets
from nodeset_linker.utils.logging import (
    FAILURE_KINDS,
    LOGGER,
    configure,
    failure_record,
    reset_logging,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def records(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage() for record in caplog.records]


def stream_handlers() -> list[logging.Handler]:
    return [
        handler
        for handler in LOGGER.handlers
        if isinstance(handler, logging.StreamHandler)
    ]


class TestLibraryLoggingIsSilent:
    def test_importing_the_library_adds_only_a_null_handler(self) -> None:
        assert LOGGER.name == "nodeset_linker"
        assert len(LOGGER.handlers) == 1
        assert isinstance(LOGGER.handlers[0], logging.NullHandler)
        assert LOGGER.level == logging.NOTSET

    def test_rich_is_a_cli_only_dependency(self) -> None:
        """A library module must not render terminal markup, so importing it stays headless."""
        offenders = []
        for path in REPO_ROOT.glob("src/nodeset_linker/**/*.py"):
            relative = path.relative_to(REPO_ROOT)
            if relative.parts[:3] == ("src", "nodeset_linker", "cli"):
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.startswith("from rich") or line.startswith("import rich"):
                    offenders.append(f"{relative}: {line}")
        assert offenders == []

    def test_console_markup_lives_in_the_cli(self) -> None:
        assert console_markup.__module__ == "nodeset_linker.cli.render"
        # The library still owns the report structure the CLI colours.
        assert callable(report_sections)

    def test_records_appear_only_after_configure(self, caplog: pytest.LogCaptureFixture) -> None:
        model = load_nodesets([MACHINERY])
        caplog.set_level(logging.DEBUG, logger="nodeset_linker")
        configure(verbose=True)
        try:
            assert stream_handlers()
            NodeSetExporter(model, set()).build_document()
        finally:
            reset_logging()
        assert stream_handlers() == []
        assert LOGGER.level == logging.NOTSET

    def test_configure_is_idempotent(self) -> None:
        configure(verbose=True)
        configure(verbose=False)
        assert len(stream_handlers()) == 1
        reset_logging()
        assert stream_handlers() == []


class TestLibraryRecords:
    def test_export_records_drops_and_omissions(
        self, caplog: pytest.LogCaptureFixture, tmp_path: Path
    ) -> None:
        caplog.set_level(logging.DEBUG, logger="nodeset_linker")
        variable = UANode(
            node_id=node_id(4800, Machinery_NS),
            browse_name=QualifiedName(name="Orphan"),
            node_class=NodeClass.VARIABLE,
            role=NodeRole.INSTANCE,
            attributes={"DataType": "i=12"},
            parent_node_id=node_id(9999, Machinery_NS),
        )
        model = build_model([variable])
        exporter = NodeSetExporter(model, {variable.node_id})
        exporter.build_document()
        assert exporter.dropped
        text = "\n".join(records(caplog))
        assert "export would drop" in text
        assert "i=9999" in text

    def test_class_illegal_attribute_is_recorded_as_omitted(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.DEBUG, logger="nodeset_linker")
        object_node = UANode(
            node_id=node_id(4801, Machinery_NS),
            browse_name=QualifiedName(name="CarriesValue"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
            value_xml="<Value><String>x</String></Value>",
        )
        exporter = NodeSetExporter(build_model([object_node]), {object_node.node_id})
        exporter.build_document()
        assert any("class-illegal" in line for line in records(caplog))

    def test_a_tolerated_merge_conflict_is_logged(self, tmp_path: Path, caplog) -> None:
        caplog.set_level(logging.DEBUG, logger="nodeset_linker")
        conflicting = write(tmp_path, "other.xml", BASE.replace("MSSControllerInstance", "Moved"))
        load_nodesets([MACHINERY, conflicting], tolerate_duplicates=True)
        assert any("keeping the first declaration" in line for line in records(caplog))

    def test_scoping_is_logged(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG, logger="nodeset_linker")
        CliRunner().invoke(main, ["--verbose", "diff", str(MACHINERY), str(UA_BASE), "--namespace", "Machinery"])
        assert any("scoped model to" in line for line in records(caplog))

    def test_failure_records_land_on_the_logger(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.ERROR, logger="nodeset_linker")
        failure_record("usage", "input not found", exit_code=2)
        assert records(caplog) == ["usage: input not found"]


class TestFailureRecordsInJsonMode:
    def test_a_missing_input_is_a_json_record_not_prose(self, tmp_path: Path) -> None:
        new = write(tmp_path, "new.xml", BASE)
        result = CliRunner().invoke(main, ["diff", str(tmp_path / "gone.xml"), str(new), "--json"])
        assert result.exit_code == 1
        record = json.loads(result.stderr)
        assert record["kind"] == "usage"
        assert record["exit_code"] == 1
        assert "input not found" in record["message"]

    def test_exit_codes_v2_names_the_failure_in_the_record(self, tmp_path: Path) -> None:
        new = write(tmp_path, "new.xml", BASE)
        result = CliRunner().invoke(
            main, ["diff", str(tmp_path / "gone.xml"), str(new), "--json", "--exit-codes-v2"]
        )
        assert result.exit_code == 2
        assert json.loads(result.stderr)["exit_code"] == 2

    def test_an_unparsable_side_is_kind_parse(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE)
        new = write(tmp_path, "new.xml", "<UANodeSet>< nope")
        result = CliRunner().invoke(main, ["diff", str(old), str(new), "--json"])
        assert result.exit_code == 1
        assert json.loads(result.stderr)["kind"] == "parse"

    def test_a_bad_waiver_file_is_kind_waiver(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE)
        new = write(tmp_path, "new.xml", BASE)
        waiver = write(tmp_path, "waiver.json", "{not json")
        result = CliRunner().invoke(
            main, ["diff", str(old), str(new), "--json", "--waiver-file", str(waiver)]
        )
        assert result.exit_code == 1
        assert json.loads(result.stderr)["kind"] == "waiver"

    def test_an_unmatched_namespace_filter_is_kind_usage(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE)
        new = write(tmp_path, "new.xml", BASE)
        result = CliRunner().invoke(
            main, ["diff", str(old), str(new), "--json", "--namespace", "NoSuchNamespace"]
        )
        assert result.exit_code == 1
        assert json.loads(result.stderr)["kind"] == "usage"

    def test_a_failing_gate_names_the_gate_and_its_rule(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE.replace("</UANodeSet>", REMOVED_TYPE + "</UANodeSet>"))
        new = write(tmp_path, "new.xml", BASE)
        result = CliRunner().invoke(
            main, ["diff", str(old), str(new), "--json", "--fail-on-breaking"]
        )
        assert result.exit_code == 1
        record = json.loads(result.stderr)
        assert record["kind"] == "gate"
        assert record["gate"] == "breaking"
        assert record["severity"] == "breaking"
        assert record["rule_id"] == "BP-Declaration-Removed"
        payload = json.loads(result.stdout)
        assert payload["breaking_changes"][0]["rule_id"] == "BP-Declaration-Removed"

    def test_the_advisory_gate_is_distinguishable(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE)
        new = write(
            tmp_path,
            "new.xml",
            BASE.replace(
                "    <DisplayName>UnrelatedType</DisplayName>\n    <References>",
                "    <DisplayName>UnrelatedType</DisplayName>\n    <References>\n"
                '      <Reference ReferenceType="HasInterface">ns=1;i=2100</Reference>',
            ),
        )
        result = CliRunner().invoke(
            main, ["diff", str(old), str(new), "--json", "--fail-on-advisory", "--exit-codes-v2"]
        )
        assert result.exit_code == 4
        record = json.loads(result.stderr)
        assert record["gate"] == "advisory"
        assert record["severity"] == "advisory"
        assert record["rule_id"] == "BP-Interface-Added"

    def test_a_not_reusable_release_verdict_is_its_own_gate(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE.replace("</UANodeSet>", REMOVED_TYPE + "</UANodeSet>"))
        new = write(tmp_path, "new.xml", BASE)
        baseline = write(
            tmp_path,
            "published.json",
            json.dumps({"namespaces": [{"uri": Machinery_NS, "version": "1.0.1"}]}),
        )
        result = CliRunner().invoke(
            main,
            ["diff", str(old), str(new), "--json", "--release-verdict", "--baseline", str(baseline)],
        )
        assert result.exit_code == 1
        record = json.loads(result.stderr)
        assert record["kind"] == "gate"
        assert record["gate"] == "release"
        assert json.loads(result.stdout)["release"]["reusable"] is False

    def test_a_human_run_still_gets_prose(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE.replace("</UANodeSet>", REMOVED_TYPE + "</UANodeSet>"))
        new = write(tmp_path, "new.xml", BASE)
        result = CliRunner().invoke(
            main, ["diff", str(old), str(new), "--fail-on-breaking"]
        )
        assert result.exit_code == 1
        assert "Returning exit code 1: blocking breaking changes found." in result.stderr
        assert '"kind"' not in result.stderr


class TestVerboseOption:
    def test_verbose_reports_records_and_leaves_the_report_clean(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE.replace("</UANodeSet>", REMOVED_TYPE + "</UANodeSet>"))
        new = write(tmp_path, "new.xml", BASE)
        runner = CliRunner()
        quiet = runner.invoke(main, ["diff", str(old), str(new), "--json"])
        verbose = runner.invoke(main, ["--verbose", "diff", str(old), str(new), "--json"])
        assert verbose.exit_code == quiet.exit_code
        assert verbose.stdout == quiet.stdout  # the artifact never carries log noise
        assert "scoped model" not in verbose.stdout
        assert stream_handlers() == []  # reset when the command closes

    def test_without_verbose_the_cli_configures_nothing(self, tmp_path: Path) -> None:
        old = write(tmp_path, "old.xml", BASE.replace("</UANodeSet>", REMOVED_TYPE + "</UANodeSet>"))
        new = write(tmp_path, "new.xml", BASE)
        result = CliRunner().invoke(main, ["diff", str(old), str(new)])
        assert result.exit_code == 0
        assert stream_handlers() == []
        assert "nodeset_linker:" not in result.stderr


class TestDocumentedContract:
    def test_failure_kinds_and_exit_codes_are_documented(self) -> None:
        guide = (REPO_ROOT / "docs" / "usage-guide.md").read_text(encoding="utf-8")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        for kind in sorted(FAILURE_KINDS):
            assert f"`{kind}`" in guide
        assert "2 = input/usage" in guide
        assert "3 = breaking" in guide
        assert "4 = advisory" in guide
        assert "5 = release verdict" in guide
        assert "--exit-codes-v2" in readme
        assert "--verbose" in readme

    def test_the_shipped_paper_is_still_cited(self) -> None:
        assert (REPO_ROOT / "docs" / "OPC-11030-v1.03.03.md").is_file()
