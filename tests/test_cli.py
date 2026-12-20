"""CLI tests using click's runner."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from tests.conftest import DATA, NODESET_SCHEMA

from nodeset_linker.cli.main import _validation_status, main
from nodeset_linker.validator.semantic import Finding, ValidationReport

CONFIG = """nodesets:\n  - {base}\n  - {machinery}\nroots:\n  - browseName=MSSControllerType\noutput: {output}\nmode: STRICT\n"""

#: Rich draws boxes with either glyph style depending on the platform; tests assert that a
#: border exists, never which characters form it.
BOX_GLYPHS = frozenset("┌┐└┘╭╮╰╯─│═║╔╗╚╝")


def config_file(tmp_path: Path) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(
        CONFIG.format(
            base=(DATA / "ua_base.xml").as_posix(),
            machinery=(DATA / "machinery.xml").as_posix(),
            output=(tmp_path / "reduced.xml").as_posix(),
        ),
        encoding="utf-8",
    )
    return path


class TestCli:
    def test_indeterminate_validation_does_not_render_as_pass(self) -> None:
        report = ValidationReport(
            indeterminate=[Finding("DEPENDENCY_UNLOADED", "cannot inspect dependency")]
        )
        assert _validation_status(report) == "INDETERMINATE"

    def test_validate_ends_with_a_status_line(self, tmp_path) -> None:
        warned = CliRunner().invoke(main, ["validate", "examples/demo1/reduced.xml"])
        assert "Status: INDETERMINATE" in warned.output

        broken = tmp_path / "broken.xml"
        broken.write_text(
            (DATA / "machinery.xml").read_text(encoding="utf-8").replace(
                "</References>",
                '<Reference ReferenceType="HasComponent">ns=1;i=99999</Reference></References>',
                1,
            ),
            encoding="utf-8",
        )
        failed = CliRunner().invoke(main, ["validate", str(broken)])
        assert failed.exit_code == 1
        assert "Status: FAILED" in failed.output

    def test_console_diff_status_line_is_not_in_machine_formats(self) -> None:
        old, new = "examples/demo4/original.xml", "examples/demo4/modified.xml"
        text = CliRunner().invoke(main, ["diff", old, new])
        gated = CliRunner().invoke(main, ["diff", old, new, "--fail-on-breaking"])
        as_json = CliRunner().invoke(main, ["diff", old, new, "--json"])
        assert "Status: REVIEW REQUIRED" in text.output
        assert "Status: BLOCKED" in gated.output
        assert "Status:" not in as_json.output

    def test_analyze_and_link_close_with_the_same_status_sentinel(self, tmp_path) -> None:
        """Every human-readable run ends on one grep-able line."""
        config = str(config_file(tmp_path))
        analyzed = CliRunner().invoke(main, ["analyze", config])
        linked = CliRunner().invoke(main, ["link", config])
        assert analyzed.output.strip().endswith("Status: PASSED")
        assert linked.output.strip().endswith("Status: PASSED")

    def test_piped_output_has_no_card_borders(self, tmp_path) -> None:
        """Cards are terminal decoration only: a redirected report stays border-free."""
        analyzed = CliRunner().invoke(main, ["analyze", str(config_file(tmp_path))])
        assert not any(glyph in analyzed.output for glyph in BOX_GLYPHS)

    def test_cards_appear_on_an_interactive_terminal(self, tmp_path, monkeypatch) -> None:
        """The headline is a card when a human is reading it, and only then.

        Only *that a border is drawn* is asserted, not which glyphs Rich happens to pick:
        it uses ``╭╮`` on Linux and ``┌┘`` on Windows.
        """
        from nodeset_linker.cli import render

        monkeypatch.setattr(render, "is_tty", lambda: True)
        with render.console.capture() as capture:
            CliRunner().invoke(main, ["analyze", str(config_file(tmp_path))])
        text = capture.get()
        assert "Analysis complete" in text
        assert any(glyph in text for glyph in BOX_GLYPHS)

    def test_console_diff_text_matches_the_written_report(self, tmp_path) -> None:
        """Colouring the console view must not change what the report says."""
        old, new = "examples/demo3/original.xml", "examples/demo3/modified.xml"
        report = tmp_path / "diff.txt"
        console = CliRunner().invoke(main, ["diff", old, new, "--impact"])
        CliRunner().invoke(main, ["diff", old, new, "--impact", "--output", str(report)])
        written = report.read_text(encoding="utf-8").strip()
        assert console.output.strip().splitlines()[:2] == written.splitlines()[:2]
        assert "BP-DataType-Immutable" in console.output
        assert "BP-DataType-Immutable" in written

    def test_output_option_help_says_what_each_command_writes(self) -> None:
        link_help = " ".join(CliRunner().invoke(main, ["link", "--help"]).output.split())
        diff_help = " ".join(CliRunner().invoke(main, ["diff", "--help"]).output.split())
        assert "export destination" in link_help
        assert "Write the report" in diff_help
        assert "not the linked NodeSet" in diff_help

    def test_findings_print_identifiers_verbatim_without_wrapping(self, monkeypatch) -> None:
        from nodeset_linker.cli.main import _render_validation, console
        from nodeset_linker.validator.semantic import Finding, ValidationReport

        long_uri = "nsu=http://example.org/" + "very/long/path/" * 6 + ";s=Node[bold]x"
        report = ValidationReport(errors=[Finding("REF_TARGET_MISSING", f"missing {long_uri}")])
        monkeypatch.setattr(console, "width", 40)
        with console.capture() as capture:
            _render_validation(report)
        text = capture.get()
        assert long_uri in text  # not split across lines, markup-like text not swallowed

    def test_progress_spinner_is_silent_when_not_a_terminal(self, tmp_path) -> None:
        from contextlib import nullcontext

        from nodeset_linker.cli.main import _working

        assert isinstance(_working("Loading"), type(nullcontext()))
        result = CliRunner().invoke(main, ["analyze", str(config_file(tmp_path))])
        assert "Loading" not in result.output

    def test_analyze_default_is_concise_and_verbose_adds_detail(self, tmp_path) -> None:
        config = str(config_file(tmp_path))
        plain = CliRunner().invoke(main, ["analyze", config])
        verbose = CliRunner().invoke(main, ["analyze", config, "--verbose"])
        assert plain.exit_code == 0 and verbose.exit_code == 0
        assert "Namespace report" not in plain.output
        assert "Namespace report" in verbose.output
        assert "dependency origins" in verbose.output

    def test_quiet_prints_a_single_result_line(self, tmp_path) -> None:
        config = str(config_file(tmp_path))
        analyzed = CliRunner().invoke(main, ["analyze", config, "--quiet"])
        linked = CliRunner().invoke(main, ["link", config, "--quiet"])
        assert analyzed.exit_code == 0 and linked.exit_code == 0
        assert len(analyzed.output.strip().splitlines()) == 1
        assert len(linked.output.strip().splitlines()) == 1
        assert (tmp_path / "reduced.xml").exists()

    def test_strict_applies_scope_requirements_and_fails_indeterminate_checks(self) -> None:
        relaxed = CliRunner().invoke(main, ["validate", str(DATA / "machinery.xml")])
        strict = CliRunner().invoke(
            main, ["validate", str(DATA / "machinery.xml"), "--strict"]
        )
        assert relaxed.exit_code == 0, relaxed.output
        assert strict.exit_code == 1
        assert "strict" in strict.output.lower()

        missing_version = CliRunner().invoke(
            main, ["validate", "examples/demo1/reduced.xml", "--strict"]
        )
        assert missing_version.exit_code == 1
        assert "MODEL_VERSION_MISSING" in missing_version.output

    def test_init_writes_a_loadable_template_and_never_overwrites(self, tmp_path) -> None:
        from nodeset_linker.config.schema import load_config

        target = tmp_path / "linker.yaml"
        result = CliRunner().invoke(main, ["init", str(target)])
        assert result.exit_code == 0, result.output
        assert load_config(target).roots

        again = CliRunner().invoke(main, ["init", str(target)])
        assert again.exit_code == 1
        assert "already exists" in again.output

    def test_examples_command_lists_demo_workflows(self) -> None:
        result = CliRunner().invoke(main, ["examples"])
        assert result.exit_code == 0
        for demo in ("demo1", "demo2", "demo3", "demo4"):
            assert demo in result.output
        assert "nodeset-linker diff" in result.output

    def test_version_reports_the_build_that_is_running(self) -> None:
        # The stale installed copy on Windows would print its own version, which is how a
        # wrong build becomes visible instead of a silently green run.
        import tomllib

        from nodeset_linker import __version__

        pyproject = Path(__file__).parents[1] / "pyproject.toml"
        expected = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
        result = CliRunner().invoke(main, ["--version"])
        assert result.exit_code == 0
        assert result.output.strip() == f"nodeset-linker, version {expected}"
        assert __version__ == expected

    def test_top_level_help_shows_workflow_examples(self) -> None:
        result = CliRunner().invoke(main, ["--help"])
        assert result.exit_code == 0
        assert "Quick start" in result.output
        assert "nodeset-linker analyze" in result.output
        assert "nodeset-linker diff" in result.output

    def test_diff_help_shows_common_release_workflow(self) -> None:
        result = CliRunner().invoke(main, ["diff", "--help"])
        assert result.exit_code == 0
        assert "Common workflows" in result.output
        assert "--impact --fail-on-breaking" in result.output
        assert "--json --impact" in result.output

    def test_external_dependency_panel_names_consumer_action(self, tmp_path) -> None:
        result = CliRunner().invoke(main, ["analyze", "examples/demo1/config.yaml"])
        assert result.exit_code == 0
        assert "Consumer action:" in result.output
        assert "load" in result.output.lower()

    def test_analyze_reports_statistics(self, tmp_path) -> None:
        result = CliRunner().invoke(main, ["analyze", str(config_file(tmp_path))])
        assert result.exit_code == 0, result.output
        assert "nodes:" in result.output
        assert "Analysis complete" in result.output
        assert "Next" in result.output
        assert "nodeset-linker link" in result.output
        assert not (tmp_path / "reduced.xml").exists()

    def test_link_writes_output(self, tmp_path) -> None:
        result = CliRunner().invoke(main, ["link", str(config_file(tmp_path))])
        assert result.exit_code == 0, result.output
        assert (tmp_path / "reduced.xml").exists()
        assert "Link complete" in result.output
        assert "Next" in result.output
        assert "nodeset-linker validate" in result.output
        assert "wrote" in result.output
        assert "Status: PASSED" in result.output

    def test_link_output_override(self, tmp_path) -> None:
        result = CliRunner().invoke(
            main, ["link", str(config_file(tmp_path)), "--output", str(tmp_path / "other.xml")]
        )
        assert result.exit_code == 0, result.output
        assert (tmp_path / "other.xml").exists()

    def test_explain_shows_chain(self, tmp_path) -> None:
        result = CliRunner().invoke(
            main, ["explain", "--node", "JobStateEnum", str(config_file(tmp_path))]
        )
        assert result.exit_code == 0, result.output
        assert "JobStateEnum" in result.output
        assert "retained because" in result.output

    def test_explain_removed_node(self, tmp_path) -> None:
        result = CliRunner().invoke(
            main, ["explain", "--node", "UnrelatedType", str(config_file(tmp_path))]
        )
        assert result.exit_code == 0, result.output
        assert "removed" in result.output

    def test_explain_unknown_node_fails_with_recovery_guidance(self, tmp_path) -> None:
        result = CliRunner().invoke(main, ["explain", "--node", "Nope", str(config_file(tmp_path))])
        assert result.exit_code == 1
        assert "error:" in result.output
        assert "No node matches" in result.output
        assert "try" in result.output.lower()
        assert "BrowseName" in result.output
        assert "NodeId" in result.output

    def test_stats_of_produced_nodeset(self, tmp_path) -> None:
        CliRunner().invoke(main, ["link", str(config_file(tmp_path))])
        result = CliRunner().invoke(main, ["stats", str(tmp_path / "reduced.xml")])
        assert result.exit_code == 0, result.output
        assert "nodes:" in result.output
        assert "Status: PASSED" in result.output

    def test_stats_verbose_is_not_the_default_shape(self, tmp_path) -> None:
        """The default report is the shared flat grammar, not a JSON block."""
        CliRunner().invoke(main, ["link", str(config_file(tmp_path))])
        result = CliRunner().invoke(main, ["stats", str(tmp_path / "reduced.xml")])
        assert '"nodes"' not in result.output
        assert "Summary" in result.output

    def test_validate_and_stats_accept_a_split_bundle(self, tmp_path) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "machinery.xml").write_text(
            (DATA / "machinery.xml").read_text(encoding="utf-8"), encoding="utf-8"
        )
        (bundle / "manifest.json").write_text(
            json.dumps(
                {
                    "export_mode": "split",
                    "namespaces": [
                        {"uri": "http://opcfoundation.org/UA/Machinery/", "output_file": "machinery.xml"}
                    ],
                }
            ),
            encoding="utf-8",
        )

        validation = CliRunner().invoke(main, ["validate", str(bundle)])
        statistics = CliRunner().invoke(main, ["stats", str(bundle / "manifest.json")])

        assert validation.exit_code == 0, validation.output
        assert "Validation" in validation.output
        assert statistics.exit_code == 0, statistics.output
        assert "nodes:" in statistics.output

    def test_schema_output_keeps_paths_intact_at_narrow_width(self, tmp_path, monkeypatch) -> None:
        from nodeset_linker.cli.main import _validate_schema, console

        bundle = tmp_path / "bundle-with-a-generously-named-directory"
        bundle.mkdir()
        source = (DATA / "machinery.xml").read_text(encoding="utf-8")
        target = bundle / "invalid.xml"
        target.write_text(
            source.replace("<UANodeSet", '<UANodeSet Bogus="1"', 1), encoding="utf-8"
        )
        monkeypatch.setattr(console, "width", 40)
        with console.capture() as capture:
            assert _validate_schema(target, NODESET_SCHEMA) == 1
        text = capture.get()
        assert "invalid.xml" in text  # never split across lines by the wrap
        assert "UANodeSet.xsd" in text

    def test_internal_error_during_schema_check_surfaces(self, tmp_path, monkeypatch) -> None:
        # A bug in the tool must not be reported as "your file is invalid": only ParseError,
        # OSError and XMLSyntaxError are turned into a validation failure.
        import importlib

        # `nodeset_linker.cli.main` is shadowed by the Click group re-exported from the
        # package, so the module itself is fetched explicitly.
        cli_module = importlib.import_module("nodeset_linker.cli.main")

        def boom(path):
            raise TypeError("internal bug in the schema check")

        monkeypatch.setattr(cli_module, "parse_xml", boom)
        with pytest.raises(TypeError):
            cli_module._validate_schema(tmp_path / "anything.xml", NODESET_SCHEMA)

    def test_bundle_schema_validation_checks_every_namespace_file(self, tmp_path) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        source = (DATA / "machinery.xml").read_text(encoding="utf-8")
        (bundle / "valid.xml").write_text(source, encoding="utf-8")
        (bundle / "invalid.xml").write_text(
            source.replace("<UANodeSet", '<UANodeSet Bogus="1"', 1), encoding="utf-8"
        )
        (bundle / "manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "export_mode": "split",
                    "namespaces": [
                        {"uri": "valid", "output_file": "valid.xml"},
                        {"uri": "invalid", "output_file": "invalid.xml"},
                    ],
                }
            ),
            encoding="utf-8",
        )

        result = CliRunner().invoke(
            main,
            ["validate", str(bundle), "--schema", str(NODESET_SCHEMA)],
            env={"COLUMNS": "1000"},
        )

        assert result.exit_code == 1, result.output
        assert "schema validation passed" in result.output
        assert "schema errors in" in result.output
        assert "invalid.xml" in result.output

    def test_bundle_reports_invalid_utf8_manifest_without_traceback(self, tmp_path) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "manifest.json").write_bytes(bytes((255,)))

        result = CliRunner().invoke(main, ["validate", str(bundle)])

        assert result.exit_code == 1
        assert "cannot read bundle manifest" in result.output
        assert "Traceback" not in result.output

    def test_bundle_rejects_unknown_manifest_schema_version(self, tmp_path) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "machinery.xml").write_text(
            (DATA / "machinery.xml").read_text(encoding="utf-8"), encoding="utf-8"
        )
        (bundle / "manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": "99.0",
                    "export_mode": "split",
                    "namespaces": [{"uri": "x", "output_file": "machinery.xml"}],
                }
            ),
            encoding="utf-8",
        )

        result = CliRunner().invoke(main, ["validate", str(bundle)])

        assert result.exit_code == 1, result.output
        assert "unsupported bundle manifest schema_version" in result.output

    def test_validate_keeps_unsupported_checks_indeterminate(self, tmp_path) -> None:
        CliRunner().invoke(main, ["link", str(config_file(tmp_path))])
        result = CliRunner().invoke(main, ["validate", str(tmp_path / "reduced.xml")])
        assert result.exit_code == 0, result.output
        assert "Status: INDETERMINATE" in result.output

    def test_validate_without_schema_does_not_claim_schema(self, tmp_path) -> None:
        CliRunner().invoke(main, ["link", str(config_file(tmp_path))])
        result = CliRunner().invoke(main, ["validate", str(tmp_path / "reduced.xml")])
        assert result.exit_code == 0, result.output
        assert "schema" not in result.output

    def test_validate_help_names_all_validation_levels(self) -> None:
        result = CliRunner().invoke(main, ["validate", "--help"])
        assert result.exit_code == 0
        assert "semantic" in result.output.lower()
        assert "--schema" in result.output
        assert "--best-practices" in result.output

    def test_validate_with_schema_checks_both(self, tmp_path) -> None:
        CliRunner().invoke(main, ["link", str(config_file(tmp_path))])
        result = CliRunner().invoke(
            main,
            ["validate", str(tmp_path / "reduced.xml"), "--schema", str(NODESET_SCHEMA)],
        )
        assert result.exit_code == 0, result.output
        assert "schema validation passed" in result.output
        assert "validation passed" in result.output

    def test_validate_reports_schema_violation_as_failure(self, tmp_path) -> None:
        CliRunner().invoke(main, ["link", str(config_file(tmp_path))])
        broken = tmp_path / "broken.xml"
        broken.write_text(
            (tmp_path / "reduced.xml")
            .read_text(encoding="utf-8")
            .replace("<UANodeSet", '<UANodeSet Bogus="1"', 1),
            encoding="utf-8",
        )
        result = CliRunner().invoke(main, ["validate", str(broken), "--schema", str(NODESET_SCHEMA)])
        assert result.exit_code == 1
        assert "schema errors" in result.output

    def test_validate_missing_schema_fails(self, tmp_path) -> None:
        CliRunner().invoke(main, ["link", str(config_file(tmp_path))])
        result = CliRunner().invoke(
            main, ["validate", str(tmp_path / "reduced.xml"), "--schema", tmp_path / "nope.xsd"]
        )
        assert result.exit_code == 1
        assert "schema not found" in result.output

    def test_invalid_config_reports_error(self, tmp_path) -> None:
        bad = tmp_path / "bad.yaml"
        bad.write_text("nodesets: []\nroots:\n  - browseName=X\n", encoding="utf-8")
        result = CliRunner().invoke(main, ["analyze", str(bad)])
        assert result.exit_code == 1
        assert "error:" in result.output

    def test_analyze_split_preview_names_planned_files(self, tmp_path) -> None:
        result = CliRunner().invoke(main, ["analyze", "examples/config_split.yaml"])
        assert result.exit_code == 0
        assert "Planned split output" in result.output
        assert "manifest.json" in result.output

    def test_analyze_with_modelling_rule_custom(self, tmp_path) -> None:
        """End-to-end: a ``modellingRule=`` rule must survive decisions over rule-less nodes."""
        config = tmp_path / "custom.yaml"
        config.write_text(
            "nodesets:\n"
            f"  - {(DATA / 'ua_base.xml').as_posix()}\n"
            f"  - {(DATA / 'machinery.xml').as_posix()}\n"
            "roots:\n  - browseName=MSSControllerType\n"
            "mode: CUSTOM\n"
            "custom:\n  retain:\n    - modellingRule=Mandatory\n",
            encoding="utf-8",
        )
        result = CliRunner().invoke(main, ["analyze", str(config)])
        assert result.exit_code == 0, result.output
        assert "nodes:" in result.output

    def test_bundle_manifest_cannot_escape_the_bundle(self, tmp_path) -> None:
        """Manifest entries are data, not trust: paths outside the bundle directory fail."""
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "machinery.xml").write_text(
            (DATA / "machinery.xml").read_text(encoding="utf-8"), encoding="utf-8"
        )
        secret = tmp_path / "secret.xml"
        secret.write_text((DATA / "ua_base.xml").read_text(encoding="utf-8"), encoding="utf-8")

        for escape in ("../secret.xml", secret.as_posix()):
            (bundle / "manifest.json").write_text(
                json.dumps({"namespaces": [{"namespaceUri": "u", "output_file": escape}]}),
                encoding="utf-8",
            )
            result = CliRunner().invoke(main, ["diff", str(bundle), str(bundle)])
            assert result.exit_code == 1, result.output
            assert "outside the bundle" in result.output

    def test_bundle_manifest_inside_the_bundle_still_loads(self, tmp_path) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "machinery.xml").write_text(
            (DATA / "machinery.xml").read_text(encoding="utf-8"), encoding="utf-8"
        )
        (bundle / "manifest.json").write_text(
            json.dumps({"namespaces": [{"namespaceUri": "u", "output_file": "machinery.xml"}]}),
            encoding="utf-8",
        )
        result = CliRunner().invoke(main, ["diff", str(bundle), str(bundle)])
        assert result.exit_code == 0, result.output

    def test_stats_and_validate_report_bad_files_without_tracebacks(self, tmp_path) -> None:
        broken = tmp_path / "broken.xml"
        broken.write_text("<UANodeSet", encoding="utf-8")  # truncated document
        for command in ("stats", "validate"):
            result = CliRunner().invoke(main, [command, str(broken)])
            assert result.exit_code == 1, result.output
            assert "error:" in result.output
            assert "Traceback" not in result.output

    def test_missing_diff_input_names_the_problem_and_expected_fix(self, tmp_path) -> None:
        missing = tmp_path / "missing.xml"
        result = CliRunner().invoke(main, ["diff", str(missing), str(DATA / "machinery.xml")])
        assert result.exit_code == 1
        assert "input not found" in result.output
        assert str(missing) in result.output
        assert "check the path" in result.output

    def test_missing_input_files_fail_without_tracebacks(self, tmp_path) -> None:
        missing = tmp_path / "missing.xml"
        for command in ("stats", "validate"):
            result = CliRunner().invoke(main, [command, str(missing)])
            assert result.exit_code == 1, result.output
            assert "error:" in result.output
            assert "Traceback" not in result.output

    def test_corrupt_schema_fails_the_validate_cleanly(self, tmp_path) -> None:
        broken_schema = tmp_path / "broken.xsd"
        broken_schema.write_text("<xs:schema xmlns:xs=", encoding="utf-8")  # truncated XSD
        result = CliRunner().invoke(
            main,
            ["validate", str(DATA / "ua_base.xml"), "--schema", str(broken_schema)],
        )
        assert result.exit_code == 1, result.output
        assert "cannot read schema" in result.output
        assert "Traceback" not in result.output
