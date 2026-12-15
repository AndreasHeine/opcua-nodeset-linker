"""Non-CLI diff API: the same report the CLI writes, as data.

`diff_bundles()` compares two :class:`~nodeset_linker.ports.ModelSource` inputs and returns the
JSON contract as a dict — the payload ``nodeset-linker diff --json`` writes — without Click,
without stdout and without exit codes.  Identifiers are keyed by ``ExpandedNodeId.as_xml()`` and
the human-readable text stays in ``labels``, so a consumer can address a node without parsing
prose.  The gate (:meth:`DiffReport.gate`) returns the same decision the CLI turns into an exit
code, so a service can enforce the release policy with the library alone.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nodeset_linker.diff.engine import diff_models
from nodeset_linker.diff.impact import apply_impact
from nodeset_linker.diff.model import DEFAULT_IMPACT_LIMIT, SemanticDiff, json_text
from nodeset_linker.diff.release import (
    GateOutcome,
    ReleaseVerdict,
    gate,
    load_baseline,
    release_verdict,
)
from nodeset_linker.diff.scoping import scope_model, validate_namespace_filters
from nodeset_linker.diff.waivers import WaiverOutcome, WaiverSet, apply_waivers
from nodeset_linker.ports import ModelSource, model_source
from nodeset_linker.repository.model import SemanticModel


@dataclass(slots=True)
class DiffReport:
    """A comparison plus the review decisions that belong to it."""

    diff: SemanticDiff
    #: The §11.3 release verdict, or ``None`` when no baseline was asked for.
    release: ReleaseVerdict | None = None
    #: What :option:`--waive` / :option:`--accept-breaking` accepted, if anything.
    waivers: WaiverOutcome | None = None
    #: Exclude filter names that matched no namespace — a notice, not a failure.
    unmatched_exclude_namespaces: tuple[str, ...] = ()

    def payload(self, *, summary_only: bool = False) -> dict[str, Any]:
        """The JSON contract as a dict — the same keys the CLI emits."""
        text = self.json_text(summary_only=summary_only)
        payload: dict[str, Any] = json.loads(text)
        return payload

    def json_text(self, *, summary_only: bool = False) -> str:
        """The JSON contract as text, byte-identical to ``diff --json``."""
        return json_text(
            self.diff,
            release=None if self.release is None else self.release.as_json(),
            waivers=None if self.waivers is None else self.waivers.as_json(),
            summary_only=summary_only,
        )

    def gate(
        self,
        *,
        fail_on_breaking: bool = False,
        fail_on_advisory: bool = False,
        exit_codes_v2: bool = False,
    ) -> GateOutcome:
        """The release decision the CLI turns into an exit code."""
        return gate(
            self.diff,
            self.release,
            fail_on_breaking=fail_on_breaking,
            fail_on_advisory=fail_on_advisory,
            exit_codes_v2=exit_codes_v2,
        )


def compare(
    old: ModelSource | Path | str,
    new: ModelSource | Path | str,
    *,
    impact: bool = False,
    impact_limit: int = DEFAULT_IMPACT_LIMIT,
    include_namespaces: tuple[str, ...] = (),
    exclude_namespaces: tuple[str, ...] = (),
    node_classes: tuple[str, ...] = (),
    context: tuple[ModelSource | Path | str, ...] = (),
    waive_rules: tuple[str, ...] = (),
    waiver_file: Path | str | None = None,
    accept_breaking: bool = False,
    show_release: bool = False,
    baseline: Path | str | None = None,
    reduced_export: bool = False,
) -> DiffReport:
    """Compare two model sources and return the report, verdict and waiver outcome.

    A path is read through :func:`~nodeset_linker.ports.model_source`, so either side may be a
    NodeSet file, a split-export directory or its manifest.  Loading tolerates an inconsistent
    re-declaration of one identifier: the merge keeps the first declaration and the report
    carries the conflict as an advisory ``BP-Merge-Conflict`` finding.
    """
    old_source = _as_source(old)
    new_source = _as_source(new)
    old_model = _load(old_source)
    new_model = _load(new_source)

    stray = validate_namespace_filters(
        [old_model, new_model],
        include_namespaces=include_namespaces,
        exclude_namespaces=exclude_namespaces,
    )
    old_model = scope_model(
        old_model,
        include_namespaces=include_namespaces,
        exclude_namespaces=exclude_namespaces,
        node_classes=node_classes,
    )
    new_model = scope_model(
        new_model,
        include_namespaces=include_namespaces,
        exclude_namespaces=exclude_namespaces,
        node_classes=node_classes,
    )

    result = diff_models(
        old_model,
        new_model,
        old_source=old_source.label,
        new_source=new_source.label,
        reduced_export=reduced_export,
    )
    result.impact_limit = impact_limit
    scoped_context = [_load(_as_source(path, "context")) for path in context]
    if impact or scoped_context:
        apply_impact(result, old_model, new_model, context=scoped_context)

    outcome = None
    if waive_rules or waiver_file is not None or accept_breaking:
        outcome = apply_waivers(
            result,
            WaiverSet.from_cli(list(waive_rules), Path(waiver_file) if waiver_file else None),
            accept_breaking=accept_breaking,
        )

    verdict = None
    if show_release or baseline is not None:
        registry = None if baseline is None else load_baseline(baseline)
        verdict = release_verdict(result, registry)
    # An exclude filter that matched nothing drops nothing; the CLI prints it as a notice, so
    # the library keeps the names on the report instead of only echoing them.
    return DiffReport(
        diff=result,
        release=verdict,
        waivers=outcome,
        unmatched_exclude_namespaces=tuple(stray),
    )


def diff_bundles(
    old: ModelSource | Path | str,
    new: ModelSource | Path | str,
    **options: Any,
) -> dict[str, Any]:
    """The JSON contract as a dict, without Click.  ``summary_only=True`` returns just counts."""
    summary_only = options.pop("summary_only", False)
    return compare(old, new, **options).payload(summary_only=summary_only)


def _as_source(source: ModelSource | Path | str, label: str | None = None) -> ModelSource:
    if isinstance(source, ModelSource):
        return source
    # A path is named the way the CLI names it, so a library payload and a CLI report carry
    # the same header text.
    return model_source(source, label or Path(source).as_posix())


def _load(source: ModelSource) -> SemanticModel:
    return source.load(tolerate_duplicates=True)
