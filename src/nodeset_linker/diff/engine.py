"""Semantic diff engine: compare model objects, never XML.

Two :class:`~nodeset_linker.repository.model.SemanticModel` instances are compared on
identity ``(namespaceUri, identifier)``.  Nothing here looks at document order, whitespace
or ``NamespaceIndex``: the repository layer already resolved indexes into namespace URIs, so
a reordered or reindexed nodeset compares as identical.

Nodes that moved to a new identifier while keeping namespace, BrowseName and node class are
reported as *renumbered* rather than as an addition plus a removal — that is what a renumbered
export actually means, and it keeps the report about the information model rather than about
the file.

This module is the dispatcher: it pairs the two models, decides which findings the release
report shows and delegates the comparisons themselves to :mod:`nodeset_linker.diff.changes`.
"""

from __future__ import annotations

from collections.abc import Mapping

from nodeset_linker.diff.changes.common import _entry, _move_reason, _sort_key, node_label
from nodeset_linker.diff.changes.entries import (
    _entry_verdicts,
    _newly_deprecated,
    _pair_renames,
    _pair_renumbering,
    _removal_verdicts,
    _type_replacements,
)
from nodeset_linker.diff.changes.metadata import _merge_conflict_findings, _namespace_changes
from nodeset_linker.diff.changes.nodes import _modified_nodes
from nodeset_linker.diff.identity import identity_text
from nodeset_linker.diff.index import ModelIndex
from nodeset_linker.diff.model import (
    BreakingChange,
    NodeModification,
    RenumberedNode,
    SemanticDiff,
)
from nodeset_linker.diff.rules import Severity
from nodeset_linker.repository.model import SemanticModel
from nodeset_linker.validator.semantic import ExternalSet, declared_external_namespaces

#: Re-exported so callers keep importing the label helper from the engine.
__all__ = ["diff_models", "node_label"]


def diff_models(
    old: SemanticModel,
    new: SemanticModel,
    *,
    old_source: str = "",
    new_source: str = "",
    reduced_export: bool = False,
) -> SemanticDiff:
    """Compare two semantic models and report the changes of the information model.

    ``reduced_export`` says the *new* file is a Linker export that deliberately ships less
    than the source: nodes whose namespace the export declares as a ``RequiredModel`` are
    reported as externalized (§11.2) instead of as removals (§3.2.16).  It is an explicit
    option, not a guess — nothing here is silently forgiven.
    """
    old_index = ModelIndex.of(old)
    new_index = ModelIndex.of(new)
    externalized: ExternalSet = (
        declared_external_namespaces(new) if reduced_export else frozenset()
    )

    gone = sorted(set(old_index.nodes) - set(new_index.nodes), key=_sort_key)
    fresh = sorted(set(new_index.nodes) - set(old_index.nodes), key=_sort_key)
    shared = sorted(set(old_index.nodes) & set(new_index.nodes), key=_sort_key)

    renumbered, removed_ids, added_ids = _pair_renumbering(gone, fresh, old_index, new_index)
    renamed, rename_removed, rename_added = _pair_renames(
        removed_ids, added_ids, old_index, new_index
    )
    renumbered.extend(renamed)
    renumbered.sort(key=lambda entry: entry.label)
    #: A paired move is one finding (§3.2.17).  References, hierarchies and data types that
    #: point at a renumbered node therefore compare through the move, not as detached children
    #: or datatype changes.
    moved: Mapping[str, str] = {
        identity_text(entry.old_node_id): identity_text(entry.new_node_id)
        for entry in renumbered
    }
    removed_ids = [identity for identity in removed_ids if identity not in rename_removed]
    added_ids = [identity for identity in added_ids if identity not in rename_added]
    removed_nodes = [old_index.nodes[node_id] for node_id in removed_ids]
    added_nodes = [new_index.nodes[node_id] for node_id in added_ids]
    replacements = _type_replacements(
        removed_nodes, _newly_deprecated(old_index, new_index, shared), added_nodes
    )

    diff = SemanticDiff(
        old_source=old_source,
        new_source=new_source,
        old_nodes=len(old_index.nodes),
        new_nodes=len(new_index.nodes),
        added=[
            _entry(
                node,
                new_index,
                verdicts=_entry_verdicts(node, new_index, old_index, replacements),
            )
            for node in added_nodes
        ],
        removed=[
            _entry(node, old_index, verdicts=_removal_verdicts(node, externalized))
            for node in removed_nodes
        ],
        modified=_modified_nodes(shared, old_index, new_index, moved),
        renumbered=renumbered,
        namespaces=_namespace_changes(old_index, new_index),
    )
    diff.breaking = _breaking_changes(diff)
    diff.advisory = _advisory_changes(diff) + _merge_conflict_findings(old, new)
    return diff


def _breaking_changes(diff: SemanticDiff) -> list[BreakingChange]:
    """Every change a consumer of the model could break on — removed types, changed fields."""
    return _findings(diff, Severity.BREAKING)


def _advisory_changes(diff: SemanticDiff) -> list[BreakingChange]:
    """Best-practices findings that should be read before a release but never gate one."""
    return _findings(diff, Severity.ADVISORY)


def _findings(diff: SemanticDiff, severity: Severity) -> list[BreakingChange]:
    """Verdicts of one severity, in report order, with the rule behind each of them."""
    entries: list[BreakingChange] = []
    for nodes, action in ((diff.removed, "removed"), (diff.added, "added")):
        for entry in nodes:
            for rule in entry.verdicts:
                if rule.severity is not severity:
                    continue
                entries.append(
                    BreakingChange(
                        label=entry.label,
                        node_id=entry.node_id,
                        reason=f"{entry.node_class} {action}",
                        severity=rule.severity,
                        rule_id=rule.rule_id,
                        rationale=rule.rationale,
                        clause=rule.clause,
                    )
                )
    changed: list[NodeModification | RenumberedNode] = [*diff.modified, *diff.renumbered]
    for modification in changed:
        for rule in modification.verdicts:
            if rule.severity is not severity:
                continue
            entries.append(
                BreakingChange(
                    label=modification.label,
                    node_id=modification.node_id,
                    reason=_move_reason(modification),
                    severity=rule.severity,
                    rule_id=rule.rule_id,
                    rationale=rule.rationale,
                    clause=rule.clause,
                )
            )
        for change in modification.changes:
            if change.verdict is None or change.verdict.severity is not severity:
                continue
            entries.append(
                BreakingChange(
                    label=modification.label,
                    node_id=modification.node_id,
                    reason=change.describe(),
                    severity=change.verdict.severity,
                    rule_id=change.verdict.rule_id,
                    rationale=change.verdict.rationale,
                    clause=change.verdict.clause,
                )
            )
    return entries
