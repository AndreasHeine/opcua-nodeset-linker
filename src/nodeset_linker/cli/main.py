"""Command line interface (Click + Rich).

nodeset-linker analyze config.yaml
nodeset-linker link config.yaml
nodeset-linker explain --node JobStateEnum config.yaml
nodeset-linker stats output.xml
nodeset-linker validate output.xml [--schema tests/data/schema/UANodeSet.xsd] [--best-practices]
nodeset-linker diff old.xml new.xml [--json | --markdown | --html] [--impact] [--breaking]
    [--advisory/--no-advisory] [--impact-limit N] [--context <file>...] [--breaking]
    [--namespace <uri>...] [--exclude-namespace <uri>...] [--node-class <class>...]
    [--fail-on-breaking] [--fail-on-advisory]
    [--waive <rule-id>] [--waiver-file <path>] [--accept-breaking]
    [--release-verdict] [--baseline <dir-or-manifest.json>]

Each diff side is a NodeSet file or a split-export bundle (a directory with ``manifest.json``).
``--namespace`` and ``--exclude-namespace`` take a NamespaceUri or the alias the report shows; a
name neither side declares is an error rather than an empty report.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import NoReturn

import click
from lxml.etree import XMLSchema, XMLSchemaParseError, XMLSyntaxError
from rich.json import JSON
from rich.markup import escape
from rich.panel import Panel
from rich.tree import Tree

from nodeset_linker import __version__
from nodeset_linker.cli.render import (
    ADVISORY,
    BREAKING,
    INFO,
    card,
    console,
    console_markup,
    fail,
    findings,
    section,
    status,
    wrote,
)
from nodeset_linker.config.schema import load_config
from nodeset_linker.diff import (
    DEFAULT_IMPACT_LIMIT,
    BreakingChange,
    GateOutcome,
    NamespaceChange,
    SemanticDiff,
    Severity,
    WaiverFileError,
    WaiverSet,
    apply_impact,
    apply_waivers,
    console_text,
    diff_models,
    gate,
    html_text,
    json_text,
    load_baseline,
    markdown_text,
    release_verdict,
    scope_model,
    validate_namespace_filters,
)
from nodeset_linker.explain.explainer import Explainer
from nodeset_linker.lint import LintReport, lint_model
from nodeset_linker.models.identifiers import ExpandedNodeId
from nodeset_linker.pipeline import LinkerPipeline
from nodeset_linker.ports import ModelSource, model_source
from nodeset_linker.reports.data import DependencyReportData, Statistics
from nodeset_linker.repository.bundle import bundle_files
from nodeset_linker.repository.model import SemanticModel, load_nodesets
from nodeset_linker.utils.errors import LinkerError, ParseError, ResolutionError
from nodeset_linker.utils.logging import (
    EXIT_FAILURE,
    EXIT_USAGE_V2,
    FailureRecord,
    configure,
    failure_json,
    failure_record,
    reset_logging,
)
from nodeset_linker.utils.xml import parse_xml
from nodeset_linker.validator.instances import InstanceFinding, validate_instances
from nodeset_linker.validator.semantic import (
    ValidationReport,
    ValidationState,
    declared_external_namespaces,
    validate_model,
)


@click.group(
    epilog="Quick start:\n"
    "  nodeset-linker analyze examples/config.yaml\n"
    "  nodeset-linker link examples/config.yaml\n"
    "  nodeset-linker validate out/reduced.xml --schema tests/data/schema/UANodeSet.xsd\n"
    "  nodeset-linker diff old.xml new.xml --impact --fail-on-breaking"
)
@click.version_option(version=__version__, prog_name="nodeset-linker")
@click.option(
    "--verbose",
    is_flag=True,
    help="Show library log records on stderr: drops, omissions, merge conflicts, scoping.",
)
@click.pass_context
def main(ctx: click.Context, verbose: bool) -> None:
    """OPC UA NodeSet Linker - semantic dependency linker and tree shaker.

    ``--version`` prints the build that is actually running: a plain ``python`` on Windows can
    resolve the stale installed ``nodeset_linker`` copy instead of ``src/``, and this line makes
    which build ran visible instead of leaving a green-looking run testing the wrong code.

    The library is silent by default (``utils.logging`` carries a ``NullHandler``); ``--verbose``
    opts the CLI into stderr records, which stay out of the report text so a JSON or Markdown
    artifact stays byte-identical.
    """
    if verbose:
        configure(verbose=True)
        ctx.call_on_close(reset_logging)


def _working(message: str) -> AbstractContextManager[object]:
    """A spinner on an interactive terminal; nothing at all in pipes and CI logs."""
    if console.is_terminal:
        return console.status(message)
    return nullcontext()


@main.command()
@click.argument("config", type=Path)
@click.option("--quiet", "-q", is_flag=True, help="Print a single result line only.")
@click.option(
    "--verbose", "-v", is_flag=True,
    help="Also print the namespace report and the dependency tree.",
)
def analyze(config: Path, quiet: bool, verbose: bool) -> None:
    """Report the reduction without writing anything."""
    try:
        with _working("Loading NodeSets, resolving roots, validating..."):
            result = LinkerPipeline(load_config(config)).analyze()
    except LinkerError as exc:
        _fail(str(exc))

    if quiet:
        stats = result.statistics
        if stats is not None:
            console.print(
                f"analyzed: {stats.retained_nodes} retained, {stats.removed_nodes} removed, "
                f"{stats.external_nodes} external",
                soft_wrap=True,
            )
        return
    _render_analysis_summary(config, result)
    _render_split_preview(result)
    _render_external(result.external)
    if verbose and result.namespace_report is not None:
        console.print(Panel(JSON(result.namespace_report.as_json()), title="Namespace report"))
    if verbose and result.dependency_report is not None:
        _render_dependency_tree(result.dependency_report)
    if verbose and result.statistics is not None:
        _render_statistics(result.statistics)
    if result.validation is not None:
        _render_validation(result.validation)
    _render_status(
        "FAILED" if result.validation is not None and result.validation.errors else "PASSED"
    )


CONFIG_TEMPLATE = """\
# nodeset-linker configuration - edit the paths and roots, then run:
#   nodeset-linker analyze {name}
nodesets:
  - path/to/Opc.Ua.NodeSet2.xml
  - path/to/YourCompanionSpec.NodeSet2.xml

mode: STRICT            # STRICT | OPTIONAL_AWARE | RUNTIME | CUSTOM

roots:
  - browseName=YourRootType

external: []            # ModelUris the consumer provides, e.g. http://opcfoundation.org/UA/

output: out/reduced.xml
"""


@main.command()
@click.argument("path", type=Path, default=Path("nodeset-linker.yaml"))
def init(path: Path) -> None:
    """Write a starter configuration file (never overwrites an existing one)."""
    if path.exists():
        _fail(f"{path} already exists; choose another name or delete it first")
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CONFIG_TEMPLATE.format(name=path.as_posix()), encoding="utf-8", newline="\n")
    console.print(f"[green]wrote[/] {path}", soft_wrap=True)
    console.print("Next: edit nodesets and roots, then run:")
    console.print(f"  nodeset-linker analyze {path}", soft_wrap=True, markup=False)


@main.command()
def examples() -> None:
    """List the bundled demos and the command that runs each one."""
    rows = (
        ("demo1", "reduce the ShowCase model", "nodeset-linker link examples/demo1/config.yaml"),
        (
            "demo2",
            "split export into a clean directory",
            "nodeset-linker link examples/demo2/config.yaml --output out/demo2",
        ),
        (
            "demo3",
            "diff + impact + breaking gate",
            "nodeset-linker diff examples/demo3/original.xml examples/demo3/modified.xml "
            "--impact --fail-on-breaking",
        ),
        (
            "demo4",
            "standard-type changes and release gate",
            "nodeset-linker diff examples/demo4/original.xml examples/demo4/modified.xml "
            "--impact --fail-on-breaking",
        ),
        (
            "demo5",
            "official Machinery type (requires submodule)",
            "nodeset-linker link examples/demo5/config.yaml --output out/demo5.xml",
        ),
        (
            "companion-showcase",
            "machine instance with official companions (requires submodule)",
            "nodeset-linker analyze examples/companion-showcase/config.yaml",
        ),
    )
    for name, purpose, command in rows:
        console.print(f"[bold]{name}[/] - {purpose}", soft_wrap=True)
        console.print(f"  {command}", soft_wrap=True, markup=False)


@main.command()
@click.argument("config", type=Path)
@click.option(
    "--output", "-o", type=Path, default=None,
    help="Override the export destination: the file (merged) or directory (split).",
)
@click.option("--quiet", "-q", is_flag=True, help="Print a single result line only.")
def link(config: Path, output: Path | None, quiet: bool) -> None:
    """Reduce the nodesets and write merged or namespace-split output.

    Models listed under ``external`` are referenced but not shipped: their declarations are
    left out while the references, namespace URI and ``RequiredModel`` entry stay in the
    file, so the importing application has to make those models available itself.
    """
    try:
        cfg = load_config(config)
        if output is not None:
            if cfg.export is not None:
                key = "directory" if cfg.export.mode == "split" else "file"
                cfg = cfg.model_copy(
                    update={"export": cfg.export.model_copy(update={key: str(output)})}
                )
            else:
                cfg = cfg.model_copy(update={"output": str(output)})
        with _working("Reducing and writing NodeSets..."):
            result = LinkerPipeline(cfg).run()
    except LinkerError as exc:
        _fail(str(exc))

    if quiet:
        written = result.manifest_path or result.output_path
        console.print(
            f"linked: wrote {written}" if written else "linked: nothing written",
            soft_wrap=True,
            markup=False,
        )
        return
    _render_link_summary(result)
    _render_external(result.external)
    has_output = result.manifest_path is not None or result.output_path is not None
    _render_status("PASSED" if has_output else "PASSED WITH WARNINGS")


@main.command()
@click.argument("config", type=Path)
@click.option("--node", "-n", "node", required=True, help="BrowseName, DisplayName or NodeId.")
def explain(config: Path, node: str) -> None:
    """Explain why a node is retained (or why it was removed)."""
    try:
        cfg = load_config(config)
        result = LinkerPipeline(cfg).analyze()
        explanation = Explainer(result.model, result.closure).explain(node)
    except LinkerError as exc:
        _fail(str(exc))

    if explanation.retained:
        tree = Tree(f"[bold green]{explanation.node_label}[/] retained because:")
        for hop in explanation.hops or []:
            tree.add(hop)
        console.print(tree)
        _render_status("PASSED")
    else:
        console.print(
            f"[red]{explanation.node_label}[/] removed - not reachable from any selected root"
        )
        _render_status("PASSED WITH WARNINGS")


@main.command()
@click.argument("output", type=Path)
@click.option(
    "--stream",
    is_flag=True,
    help="Read each document incrementally instead of building a DOM tree. The hardened parser "
    "and the byte cap are unchanged.",
)
def stats(output: Path, stream: bool) -> None:
    """Show node statistics of a produced NodeSet or split-export bundle."""
    try:
        model = load_nodesets(bundle_files(output, "input"), stream=stream)
    except LinkerError as exc:
        _fail(str(exc))
    section(
        "Summary",
        [
            f"nodes: {model.node_count()}",
            f"namespaces: {len(model.namespaces)}",
            f"edges: {sum(len(node.references) for node in model.iter_nodes())}",
        ],
    )
    _render_status("PASSED")


@main.command(
    epilog="Validation levels:\n"
    "  default: semantic model checks\n"
    "  --schema: add XML/XSD validation\n"
    "  --best-practices: add advisory review findings\n"
    "  --instance-conformance --instance ID: check selected instance hierarchies"
)
@click.argument("output", type=Path)
@click.option(
    "--schema",
    type=Path,
    default=None,
    help="Also validate the XML against a UANodeSet.xsd (e.g. tests/data/schema/UANodeSet.xsd).",
)
@click.option(
    "--best-practices",
    is_flag=True,
    help="Also report OPC 11030 best practices; advisory findings never fail the command.",
)
@click.option(
    "--fail-on-best-practices",
    is_flag=True,
    help="Exit with code 1 when the best-practice check finds any advisory or information item.",
)
@click.option(
    "--strict",
    is_flag=True,
    help="Treat semantic validation warnings as failures (exit code 1).",
)
@click.option(
    "--stream",
    is_flag=True,
    help="Read each document incrementally instead of building a DOM tree. The hardened parser "
    "and the byte cap are unchanged.",
)
@click.option("--instance-conformance", is_flag=True, help="Check selected instance hierarchies.")
@click.option(
    "--instance", "instance_ids", multiple=True, help="Instance ExpandedNodeId; repeatable."
)
@click.option(
    "--context", "context_paths", multiple=True, type=Path,
    help="Additional type NodeSet or bundle; repeatable.",
)
@click.option(
    "--assume-complete", is_flag=True,
    help="Treat the selected instance hierarchies as complete snapshots.",
)
@click.option(
    "--fail-on-indeterminate", is_flag=True, help="Fail when an instance check cannot be decided."
)
@click.option(
    "--include-nested-instances", is_flag=True,
    help="Also check reachable nested Objects and Variables against their own types.",
)
def validate(
    output: Path,
    schema: Path | None,
    best_practices: bool,
    fail_on_best_practices: bool,
    strict: bool,
    stream: bool,
    instance_conformance: bool,
    instance_ids: tuple[str, ...],
    context_paths: tuple[Path, ...],
    assume_complete: bool,
    fail_on_indeterminate: bool,
    include_nested_instances: bool,
) -> None:
    """Validate a NodeSet file or split bundle: semantics, and XSD when ``--schema`` is given.

    Without ``--schema`` this is *semantic* validation only — reference targets, type
    hierarchies, encodings, namespace links and subset markers.  Schema conformance is a
    separate check and is only claimed when a schema was actually supplied.

    A ``RequiredModel`` whose declarations are not in the file is read as an external
    dependency: references into it are accepted, references into any other namespace that
    the file does not contain are errors.

    ``--best-practices`` adds the OPC 11030 lint pass on top of the semantic findings. Its
    findings are advisory and information only, so they do not change the exit code by default.
    ``--fail-on-best-practices`` opts into a draft-authoring gate and runs the same pass even when
    ``--best-practices`` was not separately specified.

    ``--instance-conformance`` checks selected ``--instance`` roots against type declarations.
    It is a partial hierarchy check, not certification. Missing children are indeterminate unless
    ``--assume-complete`` asserts a complete snapshot; ``--context`` loads additional models.
    ``--include-nested-instances`` also checks reachable instances against their own types.
    """
    if instance_conformance and not instance_ids:
        raise click.UsageError("--instance-conformance requires at least one --instance")
    if not instance_conformance and (
        instance_ids or context_paths or assume_complete or fail_on_indeterminate
        or include_nested_instances
    ):
        raise click.UsageError("instance options require --instance-conformance")
    roots: list[ExpandedNodeId] = []
    for value in instance_ids:
        try:
            root = ExpandedNodeId.parse(value)
            if root.namespace.startswith("index:") or root.server_uri is not None:
                raise ValueError("use a namespace URI and a local server")
            roots.append(root)
        except ValueError as exc:
            raise click.BadParameter(str(exc), param_hint="--instance") from exc
    failures = 0
    instance_warnings = False
    lint_report: LintReport | None = None
    try:
        files = bundle_files(output, "input")
        model = load_nodesets(files, stream=stream)
        instance_model = model
        if context_paths:
            context_files = [
                path for context in context_paths for path in bundle_files(context, "context")
            ]
            instance_model = load_nodesets([*files, *context_files], stream=stream)
    except LinkerError as exc:
        _fail(str(exc))
    if schema is not None:
        for path in files:
            failures += _validate_schema(path, schema)
    validation_model = instance_model if context_paths else model
    report = validate_model(
        validation_model,
        external=declared_external_namespaces(validation_model),
        # The strict validator targets the pinned OPC 10000-6 1.05.07 scope, whose
        # ModelVersion requirement applies. Compatibility validation lacks source-edition
        # evidence and therefore keeps missing values indeterminate.
        model_version_required=True if strict else None,
    )
    _render_validation(report)
    if instance_conformance:
        instance_report = validate_instances(
            instance_model, roots, assume_complete=assume_complete,
            include_nested=include_nested_instances,
        )
        section("Instance conformance", [
            f"instances: {instance_report.instances_checked}; checks: {instance_report.checked}; "
            f"violations: {len(instance_report.errors)}; "
            f"indeterminate: {len(instance_report.indeterminate)}",
            "Partial checks only; this is not server certification.",
        ])
        findings([_instance_finding_text(item) for item in instance_report.errors], colour=BREAKING)
        findings(
            [_instance_finding_text(item) for item in instance_report.indeterminate],
            colour=ADVISORY,
        )
        failures += len(instance_report.errors)
        instance_warnings = bool(instance_report.indeterminate)
        if fail_on_indeterminate and instance_warnings:
            failures += len(instance_report.indeterminate)
    if best_practices or fail_on_best_practices:
        lint_report = lint_model(model)
        _render_lint(lint_report)
    if not report.ok:
        failures += len(report.errors)
    if strict and report.ok and (report.warnings or report.indeterminate):
        click.echo(
            "Returning exit code 1: --strict treats warnings and indeterminate checks "
            "as failures.",
            err=True,
        )
        failures += len(report.warnings) + len(report.indeterminate)
    if fail_on_best_practices and lint_report is not None and lint_report.findings:
        click.echo("Returning exit code 1: best-practice authoring findings found.", err=True)
        failures += len(lint_report.findings)
    if failures:
        _render_status("FAILED")
        raise SystemExit(1)
    _render_status("PASSED WITH WARNINGS" if instance_warnings else _validation_status(report))


def _instance_finding_text(item: InstanceFinding) -> str:
    path = "/".join(item.path) or "/"
    declaration = f" declaration={item.declaration.as_xml()}" if item.declaration else ""
    return (
        f"{item.code}: instance={item.instance.as_xml()} path={path}"
        f"{declaration}: {item.message}"
    )


@main.command(
    epilog="Common workflows:\n"
    "  nodeset-linker diff old.xml new.xml --impact --fail-on-breaking\n"
    "  nodeset-linker diff old.xml new.xml --markdown --output diff.md\n"
    "  nodeset-linker diff old.xml new.xml --json --impact --fail-on-breaking"
)
@click.argument("old", type=Path)
@click.argument("new", type=Path)
@click.option("--json", "as_json", is_flag=True, help="Machine-readable JSON for CI/CD.")
@click.option("--markdown", is_flag=True, help="Markdown report for a release note or PR.")
@click.option("--html", is_flag=True, help="Self-contained HTML report.")
@click.option(
    "--summary-only",
    is_flag=True,
    help="Print only summary and release-verdict sections.",
)
@click.option(
    "--show-values",
    is_flag=True,
    help="Include raw instance <Value> XML in human-readable reports.",
)
@click.option("--impact", is_flag=True, help="Show the dependent nodes of every change.")
@click.option(
    "--impact-limit",
    type=int,
    default=DEFAULT_IMPACT_LIMIT,
    show_default=True,
    help="How many impacted nodes an entry lists; the reported count stays exact.",
)
@click.option(
    "--context",
    "context_paths",
    multiple=True,
    type=Path,
    help="Consumer models whose dependencies are counted as well — a sibling companion spec "
    "or the spec whose nodes the release externalized.",
)
@click.option("--breaking", "breaking_only", is_flag=True, help="Report breaking changes only.")
@click.option(
    "--advisory/--no-advisory",
    "include_advisory",
    default=True,
    help="Show or hide the advisory findings that do not block a release.",
)
@click.option(
    "--fail-on-breaking",
    is_flag=True,
    help="Exit with code 1 when the diff contains a breaking change.",
)
@click.option(
    "--fail-on-advisory",
    is_flag=True,
    help="Exit with code 1 when the diff contains an advisory finding.",
)
@click.option(
    "--waive",
    "waive_rules",
    multiple=True,
    metavar="RULE_ID",
    help="Waive findings of this rule id; repeatable, advisory and information only.",
)
@click.option(
    "--waiver-file",
    type=Path,
    default=None,
    help="JSON waiver file: {rule, namespace?, node?, reason}; advisory and information only.",
)
@click.option(
    "--accept-breaking",
    is_flag=True,
    help="Acknowledge breaking findings: they stay in the report and the gate does not fail.",
)
@click.option(
    "--release-verdict",
    "show_release",
    is_flag=True,
    help="Answer the release question: may each NamespaceUri be reused? (§3.3, §11.3)",
)
@click.option(
    "--baseline",
    type=Path,
    default=None,
    help="Directory or manifest.json listing the NamespaceUris already published; without it "
    "the verdict says 'baseline unknown' instead of guessing.",
)
@click.option(
    "--reduced-export",
    is_flag=True,
    help="The new file is a Linker export: nodes whose namespace it declares as a RequiredModel "
    "were externalized (§11.2), not removed (§3.2.16), so they are information.",
)
@click.option(
    "--validate",
    "validate_inputs",
    is_flag=True,
    help="Run semantic validation on both complete inputs before comparing them; a failed "
    "input aborts the diff. Reports state when their inputs were not validated.",
)
@click.option(
    "--namespace",
    "include_namespaces",
    multiple=True,
    metavar="URI_OR_ALIAS",
    help="Report only this NamespaceUri (or its alias, the declared ``Alias`` or the URI tail); "
    "repeatable. Filtering applies to both sides, so a filtered namespace reports nothing "
    "instead of looking like a removal. A name neither side declares is an error, not an "
    "empty report.",
)
@click.option(
    "--exclude-namespace",
    "exclude_namespaces",
    multiple=True,
    metavar="URI_OR_ALIAS",
    help="Drop this NamespaceUri (or its alias) from both sides; repeatable. A name neither "
    "side declares is noted on stderr.",
)
@click.option(
    "--node-class",
    "node_classes",
    multiple=True,
    metavar="CLASS",
    help="Report only this NodeClass (Variable, ObjectType, DataType, Method, Object, "
    "ReferenceType, View, VariableType, Interface); repeatable.",
)
@click.option(
    "--output", "-o", type=Path, default=None,
    help="Write the report (not the linked NodeSet) to this file; parent directories are created.",
)
@click.option(
    "--exit-codes-v2",
    is_flag=True,
    help="Use stable exit codes: 0 success, 2 input/usage, 3 breaking, "
    "4 advisory, 5 release verdict.",
)
@click.option(
    "--stream",
    is_flag=True,
    help="Read each input incrementally instead of building a DOM tree, so a large NodeSet "
    "costs only the nodes it declares. The hardened parser and the byte cap are unchanged.",
)
def diff(
    old: Path,
    new: Path,
    as_json: bool,
    markdown: bool,
    html: bool,
    summary_only: bool,
    show_values: bool,
    impact: bool,
    impact_limit: int,
    context_paths: tuple[Path, ...],
    breaking_only: bool,
    include_advisory: bool,
    fail_on_breaking: bool,
    fail_on_advisory: bool,
    waive_rules: tuple[str, ...],
    waiver_file: Path | None,
    accept_breaking: bool,
    show_release: bool,
    baseline: Path | None,
    reduced_export: bool,
    validate_inputs: bool,
    include_namespaces: tuple[str, ...],
    exclude_namespaces: tuple[str, ...],
    node_classes: tuple[str, ...],
    output: Path | None,
    exit_codes_v2: bool,
    stream: bool,
) -> None:
    """Compare two semantic OPC UA models.

    The comparison is on the parsed semantic models, never on XML: document order,
    whitespace and ``NamespaceIndex`` reassignment are not differences, because a node is
    identified by ``(namespaceUri, identifier, serverUri)``.  It reports added and removed
    nodes, reference changes, type-definition changes, BrowseName and DisplayName changes,
    modelling-rule changes, DataType definition changes (Structure fields, Enum values,
    Union alternatives, OptionSets), namespace totals and namespace release metadata.

    Each side may be one NodeSet file *or a split-export bundle* — a directory holding
    ``manifest.json`` (or that manifest itself): its namespace files are merged into one
    model, so a namespace-split release compares as the model it replaced.

    ``--validate`` validates each complete input semantically before any namespace or node-class
    scoping; a failed input aborts the comparison with its findings. It is opt-in so existing
    diff workflows retain their current behavior — every report of a comparison that did not run
    validation then states so, so an identity claim is never unmarked. It does not perform XSD
    validation.

    ``--namespace``, ``--exclude-namespace`` and ``--node-class`` scope the comparison. They
    filter *both* models, so a namespace or node class left out is simply not reported, and
    the release metadata of a filtered namespace is filtered with it (§11.1).  A namespace
    filter names the URI or the alias the report shows; a name neither side declares fails
    instead of printing an empty report.

    An inconsistent re-declaration of one identifier in the inputs does not abort the diff:
    the merge keeps the first declaration and the report states the conflict as an advisory
    ``BP-Merge-Conflict`` finding — a release review needs the diff, not a crash.

    ``--release-verdict`` answers the question the best-practices paper actually asks (§3.3,
    §11.3): may this NamespaceUri be reused, or must the release publish a versioned one?  It
    needs to know what was published, so ``--baseline`` points at a bundle manifest or a
    registry of published NamespaceUris; without one the verdict says so rather than guessing,
    and a not-reusable verdict exits with code 1.

    ``--waive`` and ``--waiver-file`` accept *advisory* and *information* findings: the finding
    stays in the report with its severity and rule id, marked ``waived``, and only the gate
    stops counting it.  A breaking finding cannot be waived; ``--accept-breaking`` acknowledges
    it, prints that acknowledgement in the report header and leaves the release verdict alone,
    because accepting a breaking change never makes a published NamespaceUri reusable (§11.3).
    """
    for path in (old, new):
        if not path.exists():
            message = (
                f"input not found: {path}\n"
                "  Problem: the NodeSet file or split bundle path does not exist.\n"
                "  Fix: check the path; for a split export, pass its directory or manifest.json."
            )
            _fail(
                message,
                kind="usage",
                exit_code=EXIT_USAGE_V2 if exit_codes_v2 else EXIT_FAILURE,
                json_mode=as_json,
            )
    try:
        old_source = model_source(old, old.as_posix(), stream=stream)
        new_source = model_source(new, new.as_posix(), stream=stream)
    except LinkerError as exc:
        _fail(str(exc), kind="usage", json_mode=as_json)
    old_model = _load_model(old_source, "old", json_mode=as_json)
    new_model = _load_model(new_source, "new", json_mode=as_json)
    if validate_inputs:
        for label, model in (("old", old_model), ("new", new_model)):
            validation = validate_model(
                model, external=declared_external_namespaces(model)
            )
            _render_validation(validation)
            if not validation.ok:
                _fail(
                    f"{label} input failed semantic validation",
                    kind="validation",
                    json_mode=as_json,
                )
    try:
        stray = validate_namespace_filters(
            [old_model, new_model],
            include_namespaces=include_namespaces,
            exclude_namespaces=exclude_namespaces,
        )
    except ResolutionError as exc:
        _fail(str(exc), kind="usage", json_mode=as_json)
    if stray:
        click.echo(
            f"--exclude-namespace matches no namespace in either side: {', '.join(stray)}",
            err=True,
        )
    old_model = _scoped(
        old_model, include_namespaces, exclude_namespaces, node_classes, json_mode=as_json
    )
    new_model = _scoped(
        new_model, include_namespaces, exclude_namespaces, node_classes, json_mode=as_json
    )

    result = diff_models(
        old_model,
        new_model,
        old_source=old.as_posix(),
        new_source=new.as_posix(),
        reduced_export=reduced_export,
    )
    # Validation ran before the comparison and aborted on any failed input, so this
    # flag reaches the report only when both inputs passed; otherwise the report is
    # marked as unvalidated.
    result.validated = validate_inputs
    result.impact_limit = impact_limit
    if context_paths:
        for path in context_paths:
            if not path.exists():
                _fail(f"no nodeset file at {path}", kind="usage", json_mode=as_json)
        try:
            sources = [model_source(path, "context", stream=stream) for path in context_paths]
        except LinkerError as exc:
            _fail(str(exc), kind="usage", json_mode=as_json)
        context = [
            _load_model(source, "context", json_mode=as_json) for source in sources
        ]
    else:
        context = []
    if impact or breaking_only or fail_on_breaking or context:
        apply_impact(result, old_model, new_model, context=context)

    outcome = None
    if waive_rules or waiver_file is not None or accept_breaking:
        try:
            waiver_set = WaiverSet.from_cli(waive_rules, waiver_file)
        except WaiverFileError as exc:
            _fail(str(exc), kind="waiver", json_mode=as_json)
        outcome = apply_waivers(result, waiver_set, accept_breaking=accept_breaking)

    release = None
    if show_release or baseline is not None:
        try:
            registry = None if baseline is None else load_baseline(baseline)
        except ValueError as exc:
            _fail(str(exc), kind="usage", json_mode=as_json)
        release = release_verdict(result, registry)

    if as_json:
        text = json_text(
            result,
            release=None if release is None else release.as_json(),
            waivers=None if outcome is None else outcome.as_json(),
            summary_only=summary_only,
        )
    elif markdown:
        text = markdown_text(
            result,
            impact=impact,
            breaking_only=breaking_only,
            include_advisory=include_advisory,
            release=release,
            waivers=outcome,
            show_values=show_values,
            summary_only=summary_only,
        )
    elif html:
        text = html_text(
            result,
            impact=impact,
            breaking_only=breaking_only,
            include_advisory=include_advisory,
            release=release,
            waivers=outcome,
            show_values=show_values,
            summary_only=summary_only,
        )
    else:
        text = console_text(
            result,
            impact=impact,
            breaking_only=breaking_only,
            include_advisory=include_advisory,
            release=release,
            waivers=outcome,
            show_values=show_values,
            summary_only=summary_only,
        )

    if output is not None:
        # A report written into a report directory: the directory is created, so a CI job
        # that asks for `dist/diff.html` does not fail on a path that does not exist yet.
        if output.parent and not output.parent.exists():
            output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(f"{text}\n", encoding="utf-8", newline="\n")
        wrote(output)
    elif as_json or markdown or html:
        click.echo(text)
    else:
        # The console view adds severity colour; the text it prints stays identical to the
        # written report, so a terminal and a redirected file never disagree about content.
        console.print(
            console_markup(
                result,
                impact=impact,
                breaking_only=breaking_only,
                include_advisory=include_advisory,
                release=release,
                waivers=outcome,
                show_values=show_values,
                summary_only=summary_only,
            ),
            soft_wrap=True,
        )

    # WP 15: the gate reads unwaived findings only.  A waiver or --accept-breaking marks a
    # finding rather than deleting it, so the report keeps the fact and the reason.  The
    # policy itself lives in diff.release.gate(), so library callers get the same contract.
    gate_outcome = gate(
        result,
        release,
        fail_on_breaking=fail_on_breaking,
        fail_on_advisory=fail_on_advisory,
        exit_codes_v2=exit_codes_v2,
    )
    if not (as_json or markdown or html or output is not None):
        # Only the human console report gets a status line; machine formats stay clean.
        _render_status(gate_outcome.status)
    if gate_outcome.reason is not None:
        # A machine-readable run gets the gate as a record instead of prose: which gate fired,
        # the rule behind it, and the exit code the process returns.
        if as_json:
            click.echo(failure_json(_gate_record(gate_outcome, result)), err=True)
        else:
            click.echo(gate_outcome.reason, err=True)
    if gate_outcome.exit_code:
        raise SystemExit(gate_outcome.exit_code)


def _gate_record(outcome: GateOutcome, result: SemanticDiff) -> FailureRecord:
    """The gate as a machine-readable failure record.

    ``gate`` names which policy fired (breaking / advisory / release), so a CI wrapper can tell
    the three apart even on the legacy exit code 1.  The rule id of the first blocking finding is
    included when the gate is a finding gate; a release verdict carries no single rule.
    """
    severity: str | None = None
    rule_id: str | None = None
    if outcome.gate == "breaking":
        severity = Severity.BREAKING.value
        rule_id = _blocking_rule(
            [*result.blocking_breaking(), *result.blocking_namespaces()]
        )
    elif outcome.gate == "advisory":
        severity = Severity.ADVISORY.value
        rule_id = _blocking_rule(
            [*result.blocking_advisory(), *result.blocking_advisory_namespaces()]
        )
    return failure_record(
        "gate",
        outcome.reason or "the release gate fired",
        exit_code=outcome.exit_code,
        rule_id=rule_id,
        severity=severity,
        gate=outcome.gate,
    )


def _blocking_rule(entries: Sequence[BreakingChange | NamespaceChange]) -> str | None:
    """The rule id a gate counted: the finding first, else the namespace entry."""
    for entry in entries:
        if entry.rule_id:
            return entry.rule_id
    return None


def _load_model(source: ModelSource, label: str, *, json_mode: bool = False) -> SemanticModel:
    """Load one diff side, tolerating an inconsistent re-declaration.

    A duplicate identifier with different semantics would otherwise abort the whole diff
    (`DuplicateNodeError`).  The tolerant merge keeps the first declaration and records the
    conflict, which the diff reports as an advisory finding — the review keeps its diff.
    """
    try:
        return source.load(tolerate_duplicates=True)
    except LinkerError as exc:
        _fail(f"{label}: {exc}", kind="parse", json_mode=json_mode)


def _scoped(
    model: SemanticModel,
    include_namespaces: tuple[str, ...],
    exclude_namespaces: tuple[str, ...],
    node_classes: tuple[str, ...],
    *,
    json_mode: bool = False,
) -> SemanticModel:
    """The library scoping, with the CLI's error rendering on top of it."""
    try:
        return scope_model(
            model,
            include_namespaces=include_namespaces,
            exclude_namespaces=exclude_namespaces,
            node_classes=node_classes,
        )
    except ResolutionError as exc:
        _fail(str(exc), kind="usage", json_mode=json_mode)


def _validate_schema(output: Path, schema: Path) -> int:
    """Validate the document against an XSD; returns the number of schema errors."""
    if not schema.exists():
        console.print(
            f"[bold red]error:[/] schema not found: {escape(str(schema))}", soft_wrap=True
        )
        raise SystemExit(1)
    try:
        document = parse_xml(output)
    except (ParseError, OSError, XMLSyntaxError) as exc:
        # Only an unreadable document is a validation failure.  A TypeError or
        # AttributeError here is a bug in the tool and must surface, not be reported to
        # the user as if their file were invalid.
        console.print(
            f"[bold red]error:[/] cannot read {escape(str(output))}: {exc}", soft_wrap=True
        )
        return 1
    try:
        xsd = XMLSchema(parse_xml(schema))
    except (ParseError, OSError, XMLSyntaxError, XMLSchemaParseError) as exc:
        # A schema that cannot be read or compiled is a failure, not a crash — but again
        # only for the input errors listed above.
        console.print(
            f"[bold red]error:[/] cannot read schema {escape(str(schema))}: {exc}", soft_wrap=True
        )
        return 1
    if xsd.validate(document):
        console.print(
            f"[green]schema validation passed[/] ({escape(str(schema))})", soft_wrap=True
        )
        return 0
    # Paths and lxml messages must stay intact: a wrapped filename is not a filename.
    console.print(f"[red]schema errors in {escape(str(output))}[/]", soft_wrap=True)
    for error in xsd.error_log:
        console.print(f"  [red]line {error.line}: {escape(error.message)}[/]", soft_wrap=True)
    return 1


def _render_link_summary(result: object) -> None:
    """A concise success headline and the written artifacts after a link run."""
    output_path = getattr(result, "output_path", None)
    manifest_path = getattr(result, "manifest_path", None)
    output_files = getattr(result, "output_files", {})
    statistics = getattr(result, "statistics", None)

    lines: list[str] = []
    if manifest_path is not None:
        lines.append(f"wrote {len(output_files)} namespace file(s) + manifest")
        lines.append(f"destination: {manifest_path.parent}")
    elif output_path is not None:
        lines.append(f"destination: {output_path}")
    else:
        lines.append("no output destination configured; no file was written")
    if isinstance(statistics, Statistics):
        lines.append(
            f"nodes: {statistics.retained_nodes} retained / "
            f"{statistics.removed_nodes} removed / {statistics.external_nodes} external"
        )
    card("Link complete", lines)

    if manifest_path is not None:
        for path in output_files.values():
            wrote(path)
        wrote(manifest_path)
    elif output_path is not None:
        wrote(output_path)
    else:
        console.print("[yellow]no output path configured; nothing written[/]")

    destination = manifest_path if manifest_path is not None else output_path
    if destination is not None:
        section(
            "Next",
            [
                f"nodeset-linker validate {destination}",
                f"nodeset-linker stats {destination}",
            ],
        )


def _render_analysis_summary(config: Path, result: object) -> None:
    """A concise headline plus the exact next command after an analyze run."""
    statistics = getattr(result, "statistics", None)
    validation = getattr(result, "validation", None)
    lines: list[str] = []
    if isinstance(statistics, Statistics):
        lines.append(
            f"nodes: [bold]{statistics.original_nodes}[/] declared → "
            f"[bold]{statistics.retained_nodes}[/] retained / "
            f"[bold]{statistics.removed_nodes}[/] removed / "
            f"[bold]{statistics.external_nodes}[/] external"
        )
        lines.append(f"reduction: {statistics.reduction_percent:.1f}%")
    if validation is not None:
        if validation.errors:
            state = f"[red]blocked ({len(validation.errors)} error(s))[/]"
        elif validation.warnings:
            state = f"[yellow]passed with {len(validation.warnings)} warning(s)[/]"
        else:
            state = "[green]passed[/]"
        lines.append(f"validation: {state}")
    card("Analysis complete", lines)

    section("Next", [f"nodeset-linker link {config}"])


def _render_statistics(statistics: Statistics | None) -> None:
    """The statistics as a JSON panel — only for `--verbose` detail."""
    if statistics is None:
        return
    console.print(Panel(JSON(statistics.as_json()), title="Statistics"))


def _render_split_preview(result: object) -> None:
    """Show planned split namespace files without writing them during analyze."""
    namespace_report = getattr(result, "namespace_report", None)
    output_files = getattr(namespace_report, "output_files", {})
    if not output_files:
        return
    files = sorted(output_files.values())
    section("Planned split output", [*files, "manifest.json"])


def _render_external(external: frozenset[str]) -> None:
    """The models this run referenced but did not ship — and what that means downstream.

    A declared dependency is not a bundled one: the file states the model and its version,
    the importing application still has to load it.
    """
    if not external:
        return
    card(
        "External dependencies",
        [f"[cyan]{uri}[/]" for uri in sorted(external)]
        + [
            "[dim]declarations not in the file; the importer must provide them[/]",
            "[bold]Consumer action:[/] load the listed models alongside this export",
        ],
        border_style="cyan",
    )


def _render_dependency_tree(report: DependencyReportData) -> None:
    tree = Tree("[bold]dependency origins[/]")
    for origin, nodes in report.origins.items():
        branch = tree.add(f"[bold cyan]{report.label(origin)}[/] -> {len(nodes)} node(s)")
        for identifier in nodes[:20]:
            branch.add(report.label(identifier))
        if len(nodes) > 20:
            branch.add(f"... {len(nodes) - 20} more")
    console.print(tree)


def _render_validation(report: ValidationReport) -> None:
    """Semantic findings in the shared grammar: counts first, then the findings themselves.

    Findings carry NodeIds and URIs: escape markup-like text and never hard-wrap them.
    """
    plain: list[str] = []
    if report.errors:
        plain.append(f"errors: {len(report.errors)}")
    if report.warnings:
        plain.append(f"warnings: {len(report.warnings)}")
    if report.indeterminate:
        plain.append(f"indeterminate checks: {len(report.indeterminate)}")
    if not plain:
        plain.append("validation passed - no findings")
    section("Validation", plain)
    if report.errors:
        findings([str(finding) for finding in report.errors], colour=BREAKING)
    if report.warnings:
        findings(
            [str(finding) for finding in report.warnings if finding not in report.indeterminate],
            colour=ADVISORY,
        )
    if report.indeterminate:
        findings([str(finding) for finding in report.indeterminate], colour=ADVISORY)


def _render_lint(report: LintReport) -> None:
    """Print the best-practice findings of a lint pass, never as errors.

    The severity buckets are the ones the diff report uses: *advisory* and *information*.  A
    lint finding is not a failure, so nothing here touches the exit code.
    """
    section("Best practices", [report.summary()])
    for severity, colour in ((Severity.ADVISORY, ADVISORY), (Severity.INFO, INFO)):
        findings([str(item) for item in report.by_severity(severity)], colour=colour)
    if not report.findings:
        console.print("[green]no best-practice findings[/]")


def _render_status(state: str) -> None:
    """The closing result line of a human-readable run: one place to look for the outcome."""
    status(state)


def _validation_status(report: ValidationReport) -> str:
    """Errors fail; missing evidence is indeterminate, never a successful validation."""
    return {
        ValidationState.PASS: "PASSED",
        ValidationState.FAIL: "FAILED",
        ValidationState.WARNING: "PASSED WITH WARNINGS",
        ValidationState.INDETERMINATE: "INDETERMINATE",
    }[report.state]


def _fail(
    message: str,
    *,
    kind: str = "usage",
    exit_code: int = EXIT_FAILURE,
    json_mode: bool = False,
    rule_id: str | None = None,
    severity: str | None = None,
) -> NoReturn:
    """Report a failure and exit.

    A human gets the prose card; a machine gets one JSON record on stderr (kind, rule id,
    severity, exit code), so a CI wrapper does not parse the sentence to learn what failed.
    The exit code stays whatever the contract says — 1 in the legacy spelling.
    """
    record = failure_record(kind, message, exit_code=exit_code, rule_id=rule_id, severity=severity)
    if json_mode:
        click.echo(failure_json(record), err=True)
    else:
        fail(message)
    raise SystemExit(exit_code)
