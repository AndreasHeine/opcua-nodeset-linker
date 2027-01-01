"""App-facing operation API: one entry per wizard operation, no Click, no subprocess.

This layer adds no semantics.  It calls the existing seams —
:class:`~nodeset_linker.pipeline.LinkerPipeline`, :func:`~nodeset_linker.diff.api.compare`,
:func:`~nodeset_linker.exporter.export` — and shapes their results into a payload a frontend renders
verbatim.  The status vocabulary is the CLI's (``PASSED`` / ``PASSED WITH WARNINGS`` / ``FAILED`` /
``REVIEW REQUIRED`` / ``BLOCKED``), so a UI result and a CI gate cannot disagree.

Run state (Idle/Running/Completed/Failed/Cancelled) is deliberately *not* modelled here: it
belongs to the transport (a worker protocol), while ``status`` is a semantic verdict.  The engine
has no cooperative cancellation point, so cancellation is transport-level (worker termination), and
a cancelled run simply never produces a response.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from nodeset_linker.config.schema import LinkerConfig, parse_config_text
from nodeset_linker.diff.api import compare
from nodeset_linker.diff.model import SemanticDiff
from nodeset_linker.exporter import export, export_split, validate_export_model
from nodeset_linker.pipeline import LinkerPipeline, LinkResult
from nodeset_linker.ports import BundleSource, ModelSource, NodeSetSource
from nodeset_linker.repository.model import SemanticModel
from nodeset_linker.resolver.roots import RootResolver, RootSelector
from nodeset_linker.utils.errors import (
    ExportError,
    LinkerError,
    ParseError,
    ResolutionError,
    RuleError,
    ValidationError,
)
from nodeset_linker.utils.schema import validate_source_document
from nodeset_linker.validator.semantic import ValidationReport

#: The five statuses a run can end in.  ``FAILED`` and ``PASSED WITH WARNINGS`` come from the
#: validation pass; the other three are the release verdict (``nodeset_linker.diff.release``).
Status = Literal["PASSED", "PASSED WITH WARNINGS", "FAILED", "REVIEW REQUIRED", "BLOCKED"]

#: The operations the wizard can ask for.
Operation = Literal[
    "load",
    "roots",
    "reduce",
    "validate",
    "explain",
    "diff",
    "export",
    "export_split",
]

#: Machine-readable failure kinds, so a UI diagnoses instead of showing a traceback.
_FAILURE_KINDS: dict[type[LinkerError], str] = {
    ParseError: "parse",
    ResolutionError: "resolution",
    ValidationError: "validation",
    ExportError: "export",
    RuleError: "config",
}


@dataclass(frozen=True, slots=True)
class AppRequest:
    """One wizard operation, expressed with the same inputs the CLI takes."""

    operation: Operation
    #: Either a built config or the YAML text the form produced; never both.
    config: LinkerConfig | None = None
    config_text: str | None = None
    #: NodeSet documents for ``load``/``roots``/``reduce``/``validate``/``explain``/``export``.
    nodesets: tuple[str, ...] = ()
    #: A split-export bundle (directory or its manifest) instead of loose documents.
    bundle: str | None = None
    #: Read incrementally, which is what large companion specs need.
    stream: bool = False
    #: ``explain`` query: a BrowseName or an identifier.
    query: str | None = None
    #: The two sides of ``diff``.
    old: str | None = None
    new: str | None = None
    impact: bool = True
    waive_rules: tuple[str, ...] = ()
    waiver_file: str | None = None
    accept_breaking: bool = False
    #: Where ``export``/``export_split`` writes.  The browser passes a MEMFS path.
    output: str | None = None
    #: Report which node each root selector matches, for the wizard's chips.
    preview_roots: bool = False


@dataclass(frozen=True, slots=True)
class Finding:
    """One validation or diff finding, already flattened for rendering."""

    severity: Literal["breaking", "advisory", "info", "error", "warning"]
    code: str
    message: str
    rule_id: str | None = None
    clause: str | None = None
    node_id: str | None = None
    waived: bool = False


@dataclass(frozen=True, slots=True)
class AppResponse:
    """What one operation produced.  Everything here is JSON-serialisable."""

    operation: Operation
    status: Status
    #: Counts the CLI prints: statistics, node totals, finding totals.
    summary: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    #: Artifact descriptors: path, byte size and SHA-256 of what the engine wrote.
    artifacts: dict[str, Any] = field(default_factory=dict)
    #: What the wizard may do next, derived from the gates rather than from UI guesswork.
    next_actions: tuple[str, ...] = ()
    #: The exit code the CLI would return for this result.
    exit_code: int = 0

    def as_json(self, *, indent: int | None = 2) -> str:
        return json.dumps(
            {
                "operation": self.operation,
                "status": self.status,
                "summary": self.summary,
                "findings": [
                    {
                        "severity": finding.severity,
                        "code": finding.code,
                        "message": finding.message,
                        "rule_id": finding.rule_id,
                        "clause": finding.clause,
                        "node_id": finding.node_id,
                        "waived": finding.waived,
                    }
                    for finding in self.findings
                ],
                "artifacts": self.artifacts,
                "next_actions": list(self.next_actions),
                "exit_code": self.exit_code,
            },
            indent=indent,
        )


def run_operation(request: AppRequest) -> AppResponse:
    """Run one operation and return a renderable response.

    Engine errors become a ``FAILED`` response with a kinded finding; nothing propagates as an
    exception, because a worker has to deliver a diagnosis rather than a traceback.
    """
    handler = _HANDLERS.get(request.operation)
    if handler is None:
        return _failed(request.operation, "config", f"unknown operation: {request.operation!r}")
    try:
        return handler(request)
    except ValidationError as error:
        report = error.findings
        findings = (
            _validation_findings(report)
            if report is not None
            else [_finding("error", "validation", str(error))]
        )
        return AppResponse(
            operation=request.operation,
            status="FAILED",
            summary={"kind": "validation", "errors": len(findings)},
            findings=findings,
            next_actions=("adjust_roots", "adjust_mode"),
            exit_code=1,
        )
    except ExportError as error:
        findings = (
            _validation_findings(error.findings)
            if error.findings is not None
            else [_finding("error", "export", str(error))]
        )
        return AppResponse(
            operation=request.operation,
            status="FAILED",
            summary={
                "kind": "export",
                "message": str(error),
                "errors": len(error.findings.errors) if error.findings else 1,
            },
            findings=findings,
            next_actions=_RECOVERY["export"],
            exit_code=1,
        )
    except LinkerError as error:
        return _failed(request.operation, _FAILURE_KINDS.get(type(error), "engine"), str(error))


def config_json_schema() -> dict[str, Any]:
    """The JSON Schema of :class:`~nodeset_linker.config.schema.LinkerConfig`.

    The form is generated from this, so the UI cannot invent semantics or drift from validation:
    unknown keys are refused by ``extra="forbid"`` and the rule spellings are the ones the model
    accepts.
    """
    return LinkerConfig.model_json_schema()


def _config(request: AppRequest) -> LinkerConfig:
    if request.config is not None and request.config_text is not None:
        raise RuleError("pass either a config object or config text, not both")
    if request.config is not None:
        return request.config
    if request.config_text is None:
        raise RuleError("this operation needs a config: config or config_text")
    return parse_config_text(request.config_text, origin="wizard")


def _source(request: AppRequest, config: LinkerConfig) -> ModelSource:
    if request.bundle is not None:
        return BundleSource(request.bundle, "bundle", stream=request.stream)
    paths = request.nodesets or tuple(config.nodesets)
    if not paths:
        raise ResolutionError("no nodeset given: pass nodesets or a bundle")
    return NodeSetSource(paths, "wizard", stream=request.stream)


def _load_model(request: AppRequest) -> tuple[LinkerConfig, SemanticModel]:
    config = _config(request)
    return config, _source(request, config).load(tolerate_duplicates=True)


def _run(request: AppRequest) -> LinkResult:
    """The reduction, without exporting: closure, retention, statistics, validation."""
    config = _config(request)
    return LinkerPipeline(config, _source(request, config)).run(export_output=False)


def _statistics(result: LinkResult) -> dict[str, Any]:
    stats = result.statistics
    if stats is None:
        return {}
    payload: dict[str, Any] = json.loads(stats.as_json())
    return payload


def _validation_status(report: ValidationReport) -> Status:
    """The closing state of a validation pass — the same rule the CLI applies."""
    if report.errors:
        return "FAILED"
    return "PASSED WITH WARNINGS" if report.warnings else "PASSED"


def _validation_findings(report: ValidationReport) -> list[Finding]:
    errors = [
        _finding(
            "error", finding.code, str(finding),
            node_id=finding.node_id.as_xml() if finding.node_id else None,
        )
        for finding in report.errors
    ]
    warnings = [
        _finding(
            "warning", finding.code, str(finding),
            node_id=finding.node_id.as_xml() if finding.node_id else None,
        )
        for finding in report.warnings
    ]
    return [*errors, *warnings]


def _finding(
    severity: Literal["error", "warning", "breaking", "advisory", "info"],
    code: str,
    message: str,
    *,
    rule_id: str | None = None,
    clause: str | None = None,
    node_id: str | None = None,
    waived: bool = False,
) -> Finding:
    return Finding(
        severity=severity,
        code=code,
        message=message,
        rule_id=rule_id,
        clause=clause,
        node_id=node_id,
        waived=waived,
    )


def _diff_findings(diff: SemanticDiff) -> list[Finding]:
    """Breaking and advisory findings, with their rule id and clause citation kept."""
    findings: list[Finding] = []
    for entry in [*diff.breaking, *diff.advisory]:
        payload = entry.as_json()
        findings.append(
            _finding(
                "breaking" if payload["breaking"] else "advisory",
                payload["rule_id"] or "BP-Change-Neutral",
                payload["reason"],
                rule_id=payload["rule_id"],
                clause=payload["clause"],
                node_id=payload["node_id"],
                waived=bool(payload.get("waived")),
            )
        )
    return findings


def _artifact(path: Path) -> dict[str, Any]:
    document = path.read_bytes()
    return {
        "path": path.as_posix(),
        "bytes": len(document),
        "sha256": hashlib.sha256(document).hexdigest(),
    }


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


#: What the wizard may do after a failure of each kind — nothing here may dead-end.
_RECOVERY: dict[str, tuple[str, ...]] = {
    "parse": ("fix_documents",),
    "resolution": ("adjust_roots",),
    "validation": ("adjust_roots", "adjust_mode"),
    "export": ("validate", "adjust_mode"),
    "config": ("fix_config",),
    "engine": (),
}


def _failed(operation: Operation, kind: str, message: str) -> AppResponse:
    return AppResponse(
        operation=operation,
        status="FAILED",
        summary={"kind": kind},
        findings=[_finding("error", kind, message)],
        next_actions=_RECOVERY.get(kind, ()),
        exit_code=1,
    )


def _class_counts(model: SemanticModel) -> dict[str, int]:
    counts: dict[str, int] = {}
    for node in model.iter_nodes():
        name = node.node_class.value
        counts[name] = counts.get(name, 0) + 1
    return counts


def _schema_check(request: AppRequest) -> list[str]:
    """Schema-check each input document against the bundled XSD; refusals become findings."""
    refused: list[str] = []
    paths = [Path(path) for path in request.nodesets]
    if request.bundle is not None:
        paths = BundleSource(request.bundle, "bundle").files()
    for path in paths:
        try:
            validate_source_document(path)
        except ExportError as error:
            refused.append(str(error))
    return refused


def _load(request: AppRequest) -> AppResponse:
    """Parse the documents and report what they declare — no reduction, no artifact."""
    config, model = _load_model(request)
    schema_refusals = _schema_check(request)
    conflicts = [
        _finding(
            "warning",
            "MERGE_CONFLICT",
            conflict.describe(),
            node_id=conflict.node_id.as_xml(),
        )
        for conflict in model.conflicts
    ]
    findings = [*conflicts, *(_finding("error", "SCHEMA", line) for line in schema_refusals)]
    status: Status = "FAILED" if schema_refusals else (
        "PASSED WITH WARNINGS" if conflicts else "PASSED"
    )
    return AppResponse(
        operation="load",
        status=status,
        summary={
            "nodes": len(model.nodes),
            "namespaces": len(model.namespaces),
            "namespace_uris": sorted(model.namespaces),
            "node_classes": _class_counts(model),
            "merge_conflicts": len(model.conflicts),
            "schema_refusals": len(schema_refusals),
            "roots_declared": len(config.roots),
        },
        findings=findings,
        exit_code=1 if status == "FAILED" else 0,
        next_actions=("roots", "reduce") if status != "FAILED" else ("fix_documents",),
    )


def _roots(request: AppRequest) -> AppResponse:
    """Resolve the root selectors, optionally previewing what each one matches."""
    config, model = _load_model(request)
    selectors = [RootSelector.parse(text) for text in config.roots]
    resolver = RootResolver(model)
    resolved = resolver.resolve(selectors)
    return AppResponse(
        operation="roots",
        status="PASSED",
        summary={
            "roots": [node_id.as_xml() for node_id in resolved],
            "root_count": len(resolved),
            "matches": resolver.preview(selectors) if request.preview_roots else [],
        },
        next_actions=("reduce",),
    )


def _reduce(request: AppRequest) -> AppResponse:
    """The reduction itself: statistics and validation findings, no artifact."""
    config = _config(request)
    result = _run(request)
    report = result.validation
    assert report is not None
    if config.validate_before_export:
        # Pipeline validation intentionally knows about source declarations. Export validation must
        # validate the exact reduced file with removed declarations absent. Report those same
        # blockers in Analysis so a user never sees a green analysis followed by an unexplained
        # export refusal.
        report = validate_export_model(
            result.export_model or result.model,
            result.retained,
            external=result.external,
        )
    return AppResponse(
        operation="reduce",
        status=_validation_status(report),
        summary=_statistics(result),
        findings=_validation_findings(report),
        artifacts={"roots": [node_id.as_xml() for node_id in result.closure.roots]},
        exit_code=1 if report.errors else 0,
        next_actions=(
            ("explain", "export", "export_split", "diff")
            if not report.errors
            else ("adjust_roots", "adjust_mode")
        ),
    )


def _validate(request: AppRequest) -> AppResponse:
    """The reduction asked for as its own step: findings only, no artifacts."""
    response = _reduce(request)
    return AppResponse(
        operation="validate",
        status=response.status,
        summary=response.summary,
        findings=response.findings,
        exit_code=response.exit_code,
        next_actions=(
            ("export", "export_split")
            if response.status != "FAILED"
            else ("adjust_roots", "adjust_mode")
        ),
    )


def _explain(request: AppRequest) -> AppResponse:
    if request.query is None:
        raise ResolutionError("explain needs a query: a BrowseName or an identifier")
    result = _run(request)
    explanation = result.explainer().explain(request.query)
    return AppResponse(
        operation="explain",
        status="PASSED" if explanation.retained else "PASSED WITH WARNINGS",
        summary={
            "query": request.query,
            "node_id": explanation.node_id.as_xml(),
            "retained": explanation.retained,
            "reason": explanation.reason,
            "hops": explanation.hops or [],
            "text": explanation.render(),
        },
        findings=(
            []
            if explanation.retained
            else [
                _finding(
                    "warning",
                    "NOT_RETAINED",
                    explanation.render(),
                    node_id=explanation.node_id.as_xml(),
                )
            ]
        ),
        next_actions=("export", "export_split"),
    )


def _diff(request: AppRequest) -> AppResponse:
    if request.old is None or request.new is None:
        raise ResolutionError("diff needs two sides: old and new")
    report = compare(
        request.old,
        request.new,
        impact=request.impact,
        waive_rules=request.waive_rules,
        waiver_file=request.waiver_file,
        accept_breaking=request.accept_breaking,
    )
    gate = report.gate(fail_on_breaking=True)
    summary: dict[str, Any] = report.diff.summary()
    summary["gate"] = gate.status
    summary["reason"] = gate.reason
    summary["waived"] = report.diff.waived_findings()
    # The wizard never pre-validates the two sides, so this stays False; the UI must say so
    # (the CLI's rule that an identity claim from unvalidated inputs is never silent).
    summary["validated"] = report.diff.validated
    return AppResponse(
        operation="diff",
        status=gate.status,  # type: ignore[arg-type]
        summary=summary,
        findings=_diff_findings(report.diff),
        artifacts={"json_sha256": _sha256_text(report.json_text())},
        exit_code=gate.exit_code,
        next_actions=("export", "diff_bundle") if gate.exit_code == 0 else ("waive_rules",),
    )


def _destination(request: AppRequest, config: LinkerConfig, *, split: bool) -> Path:
    """Where the artifact goes: the request's ``output`` wins over the config's."""
    if request.output is not None:
        return Path(request.output)
    if config.export is not None:
        target = config.export.directory if split else config.export.file
        if target is None:
            raise ExportError(
                f"export strategy '{config.export.mode}' names no "
                + ("directory" if split else "file")
                + ": set output or the matching export field"
            )
        return Path(target)
    if config.output is not None:
        return Path(config.output)
    raise ExportError("export needs an output path: output or export")


def _export(request: AppRequest) -> AppResponse:
    """Write the merged reduced NodeSet; validation failure refuses the write."""
    config = _config(request)
    result = _run(request)
    destination = _destination(request, config, split=False)
    path = export(
        result.export_model or result.model,
        result.retained,
        destination,
        validate=config.validate_before_export,
        mark_namespace_subsets=config.mark_namespace_subsets,
        external=result.external,
    )
    return AppResponse(
        operation="export",
        status="PASSED",
        summary=_statistics(result),
        artifacts={"merged": _artifact(Path(path))},
        next_actions=("diff",),
    )


def _export_split(request: AppRequest) -> AppResponse:
    """Write the namespace-split bundle and its manifest."""
    config = _config(request)
    result = _run(request)
    destination = _destination(request, config, split=True)
    files = export_split(
        result.export_model or result.model,
        result.retained,
        destination,
        validate=config.validate_before_export,
        mark_namespace_subsets=config.mark_namespace_subsets,
        external=result.external,
    )
    manifest = Path(destination) / "manifest.json"
    archive = Path(destination).with_name(f"{Path(destination).name}.zip")
    temporary_archive = archive.with_name(f"{archive.name}.part")
    try:
        with zipfile.ZipFile(temporary_archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for path in [*files.values(), manifest]:
                bundle.write(path, arcname=path.relative_to(destination).as_posix())
        temporary_archive.replace(archive)
    except (OSError, RuntimeError, zipfile.BadZipFile) as error:
        temporary_archive.unlink(missing_ok=True)
        raise ExportError(f"could not package split export as ZIP: {error}") from error
    return AppResponse(
        operation="export_split",
        status="PASSED",
        summary=_statistics(result),
        artifacts={
            "archive": _artifact(archive),
            "manifest": _artifact(manifest),
            "files": {name: _artifact(path) for name, path in files.items()},
        },
        next_actions=("diff",),
    )


_HANDLERS: dict[str, Callable[[AppRequest], AppResponse]] = {
    "load": _load,
    "roots": _roots,
    "reduce": _reduce,
    "validate": _validate,
    "explain": _explain,
    "diff": _diff,
    "export": _export,
    "export_split": _export_split,
}
