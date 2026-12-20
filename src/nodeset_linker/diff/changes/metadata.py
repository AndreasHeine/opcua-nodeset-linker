"""Namespace declarations, release metadata and merge conflicts (§11).


Part of the semantic diff engine; see :mod:`nodeset_linker.diff.engine` for the dispatcher.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence

from nodeset_linker.diff.changes.common import (
    NamespaceTotals,
    _conformance_role,
    _is_deprecated,
    _joined,
)
from nodeset_linker.diff.index import ModelIndex
from nodeset_linker.diff.model import (
    BreakingChange,
    MetadataDelta,
    NamespaceChange,
)
from nodeset_linker.diff.rules import RuleVerdict, verdict
from nodeset_linker.models.identifiers import UA_NAMESPACE_URI, ExpandedNodeId
from nodeset_linker.models.namespace import ModelInfo, Namespace, alias_from_uri
from nodeset_linker.models.node_class import NodeClass
from nodeset_linker.models.version import canonical, is_semantic, versions_equal
from nodeset_linker.repository.model import MergeConflict, SemanticModel

_METADATA_RULES: Mapping[str, str] = {
    "alias": "namespace_alias_changed",
    "version": "namespace_version_changed",
    "publication_date": "namespace_publication_date_changed",
    "xml_schema_uri": "namespace_xml_schema_uri_changed",
    "model_version": "namespace_model_version_changed",
}

_VERSION_ATTRIBUTES = frozenset({"version", "model_version"})

_CONFLICT_ATTRIBUTES: Mapping[str, str] = {
    "version": "Version",
    "publication_date": "PublicationDate",
    "xml_schema_uri": "XmlSchemaUri",
    "model_version": "ModelVersion",
}

def _merge_conflict_findings(old: SemanticModel, new: SemanticModel) -> list[BreakingChange]:
    """Conflicts a tolerant merge carried through, reported rather than swallowed.

    A merge that kept going dropped one declaration of an identifier, so the model it produced
    is *incomplete on purpose*: which contract was published depends on which document won.
    The finding names both documents (§3.2.17 — one identifier, one declaration) and never
    blocks a release, because the diff itself is still trustworthy.
    """
    seen: dict[tuple[ExpandedNodeId, tuple[str, ...]], MergeConflict] = {}
    for conflict in [*old.conflicts, *new.conflicts]:
        seen.setdefault((conflict.node_id, conflict.paths), conflict)
    found = verdict("merge_conflict")
    return [
        BreakingChange(
            label=conflict.browse_name or conflict.node_id.identifier.as_xml(),
            node_id=conflict.node_id,
            reason=conflict.describe(),
            severity=found.severity,
            rule_id=found.rule_id,
            rationale=found.rationale,
            clause=found.clause,
        )
        for (_node_id, _paths), conflict in sorted(
            seen.items(), key=lambda item: (item[0][0].namespace, item[0][0].identifier.value)
        )
    ]

def _deprecation_counts(model: SemanticModel) -> dict[str, int]:
    """How many nodes of each namespace this model marks deprecated (§14.2)."""
    counts: Counter[str] = Counter()
    for node in model.iter_nodes():
        if _is_deprecated(node):
            counts[node.node_id.namespace] += 1
    return dict(counts)

def _conformance_declarations(model: SemanticModel) -> dict[str, int]:
    """How many ConformanceUnits and Profiles each namespace declares (§12.1, §12.2)."""
    counts: Counter[str] = Counter()
    for node in model.iter_nodes():
        if _conformance_role(node) is not None:
            counts[node.node_id.namespace] += 1
    return dict(counts)

def _namespace_changes(old: ModelIndex, new: ModelIndex) -> list[NamespaceChange]:
    """Totals *and* release metadata per namespace (§11.1, §11.2, §11.3).

    A namespace also appears when only its metadata moved — a version bump with no node
    change is a release fact, not a modelling fact, and a release note has to name it.
    """
    old_totals = _namespace_totals(old.model)
    new_totals = _namespace_totals(new.model)
    renamed = _namespace_renames(old.model, new.model, old_totals, new_totals)
    conflicts = _metadata_conflicts(new.model)
    old_deprecated = _deprecation_counts(old.model)
    new_deprecated = _deprecation_counts(new.model)
    new_conformance = _conformance_declarations(new.model)
    uris = (
        set(old_totals)
        | set(new_totals)
        | set(old.model.namespaces)
        | set(new.model.namespaces)
    ) - set(renamed.values())
    changes: list[NamespaceChange] = []
    for uri in sorted(uris):
        source = renamed.get(uri)
        before = old_totals.get(source or uri, NamespaceTotals())
        after = new_totals.get(uri, NamespaceTotals())
        metadata = _release_metadata(uri, source, old.model, new.model)
        metadata.extend(_model_deltas(uri, source, old.model, new.model))
        metadata.extend(_version_drift(uri, new.model))
        metadata.extend(conflicts.get(uri, ()))
        metadata.extend(_deprecation_delta(uri, source, old_deprecated, new_deprecated, old.model))
        if (before.nodes, before.references, before.datatypes) == (
            after.nodes,
            after.references,
            after.datatypes,
        ) and not metadata:
            continue
        verdicts: list[RuleVerdict] = []
        if source is None and uri not in old.model.namespaces and before.nodes == 0:
            verdicts.append(verdict("namespace_added"))
            # A new namespace needs its own ConformanceUnits and Profiles (§11.3, §12.1).
            if uri != UA_NAMESPACE_URI and new_conformance.get(uri, 0) == 0:
                verdicts.append(verdict("namespace_without_cu"))
        elif source is None and uri not in new.model.namespaces and after.nodes == 0:
            verdicts.append(verdict("namespace_removed"))
        changes.append(
            NamespaceChange(
                alias=new.alias(uri),
                uri=uri,
                nodes=(before.nodes, after.nodes),
                references=(before.references, after.references),
                datatypes=(before.datatypes, after.datatypes),
                metadata=tuple(metadata),
                verdicts=tuple(verdicts),
            )
        )
    return changes

def _namespace_renames(
    old: SemanticModel, new: SemanticModel, old_totals: Mapping[str, NamespaceTotals],
    new_totals: Mapping[str, NamespaceTotals],
) -> dict[str, str]:
    """Pair a namespace that vanished with one that appeared under the same alias.

    A renamed NamespaceUri is breaking (§11.3), but the diff only sees one URI leave and
    another arrive.  A shared alias *and* identical node totals is the evidence that the
    two are the same model; without it, a new namespace stays a new namespace.
    """
    gone = {uri for uri in old.namespaces if uri not in new.namespaces}
    fresh = {uri for uri in new.namespaces if uri not in old.namespaces}
    by_alias = {_namespace_label(old.namespaces[uri]): uri for uri in gone}
    pairs: dict[str, str] = {}
    for uri in fresh:
        source = by_alias.get(_namespace_label(new.namespaces[uri]))
        if source is not None and old_totals.get(source, NamespaceTotals()) == new_totals.get(
            uri, NamespaceTotals()
        ):
            pairs[uri] = source
    return pairs

def _namespace_label(namespace: Namespace) -> str:
    return namespace.alias or alias_from_uri(namespace.uri) or namespace.uri

def _release_metadata(
    uri: str, source: str | None, old: SemanticModel, new: SemanticModel
) -> list[MetadataDelta]:
    """Namespace metadata that moved between the two releases (§11.1, §11.3)."""
    deltas: list[MetadataDelta] = []
    if source is not None:
        deltas.append(MetadataDelta("uri", verdict("namespace_uri_changed"), source, uri))
    before = old.namespaces.get(source or uri)
    after = new.namespaces.get(uri)
    if before is None or after is None:
        return deltas
    for attribute, rule_kind in _METADATA_RULES.items():
        old_value = getattr(before, attribute)
        new_value = getattr(after, attribute)
        if attribute in _VERSION_ATTRIBUTES and versions_equal(old_value, new_value):
            # One release in two spellings is not a release move (Annex F.2).
            continue
        if old_value != new_value:
            deltas.append(
                MetadataDelta(attribute, verdict(rule_kind), old_value, new_value)
            )
    return deltas

def _model_deltas(
    uri: str, source: str | None, old: SemanticModel, new: SemanticModel
) -> list[MetadataDelta]:
    """What the Model table now requires: the dependency set and the versions it claims."""
    before = old.models.get(source or uri)
    after = new.models.get(uri)
    if before is None or after is None:
        return []
    deltas: list[MetadataDelta] = []
    required_before = tuple(sorted(before.required_models))
    required_after = tuple(sorted(after.required_models))
    if required_before != required_after:
        deltas.append(
            MetadataDelta(
                "required_models",
                verdict("namespace_required_model_changed"),
                _joined(required_before),
                _joined(required_after),
            )
        )
    versions_before = {
        entry.namespace_uri: _required_claim(entry) for entry in before.required_model_entries
    }
    versions_after = {
        entry.namespace_uri: _required_claim(entry) for entry in after.required_model_entries
    }
    for dependency in sorted(set(versions_before) | set(versions_after)):
        old_version = versions_before.get(dependency)
        new_version = versions_after.get(dependency)
        if versions_equal(old_version, new_version):
            continue
        deltas.append(
            MetadataDelta(
                "required_model_version",
                verdict("namespace_model_version_changed"),
                old_version,
                new_version,
                note=dependency,
            )
        )
    return deltas

def _required_claim(entry: ModelInfo) -> str | None:
    """The version a dependency claims: the comparable ``ModelVersion``, display-only else.

    Annex F.2 states a minimum version through ``ModelVersion`` and ``PublicationDate``; the
    human readable ``Version`` is the only claim older documents carry.
    """
    return entry.model_version or entry.version

def _version_drift(uri: str, new: SemanticModel) -> list[MetadataDelta]:
    """The two version claims of one namespace (§11.1, OPC 10000-6 Annex F.2, §12.41).

    ``Version`` is a display string that Annex F.2 excludes from programmatic comparisons, while
    ``ModelVersion`` is the ``SemanticVersionString`` consumers actually compare.  A padded
    display spelling of the same release — ``1.04.0`` beside ``1.4.0`` — is therefore one release,
    not a contradiction: only a numeric disagreement is reported, as an advisory to review by
    hand.  A ``ModelVersion`` that is not valid SemVer is reported separately, because it is the
    field the comparison depends on.
    """
    namespace = new.namespaces.get(uri)
    if namespace is None:
        return []
    deltas: list[MetadataDelta] = []
    if namespace.model_version is not None and not is_semantic(namespace.model_version):
        deltas.append(
            MetadataDelta(
                "model_version",
                verdict("namespace_model_version_syntax"),
                note=(
                    f"ModelVersion {namespace.model_version} of {uri} is not a "
                    "SemanticVersionString (§12.41): consumers compare this field, so spell it "
                    "as major.minor.patch without leading zeros"
                ),
            )
        )
    if namespace.version is None or namespace.model_version is None:
        return deltas
    if versions_equal(namespace.version, namespace.model_version):
        return deltas
    return [
        MetadataDelta(
            "version",
            verdict("namespace_version_drift"),
            note=(
                f"Version {namespace.version} and ModelVersion {namespace.model_version} of {uri} "
                f"state different releases ({canonical(namespace.version)} vs "
                f"{canonical(namespace.model_version)}): review which release is meant"
            ),
        )
    ]

def _deprecation_delta(
    uri: str,
    source: str | None,
    before: Mapping[str, int],
    after: Mapping[str, int],
    old: SemanticModel,
) -> list[MetadataDelta]:
    """Deprecations added inside the NamespaceUri a release kept (§14.3).

    A release that moved to another URI or introduced one did what §14.3 asks for; a namespace
    that stays published keeps accumulating nodes clients should stop using and can never drop.
    """
    if source is not None or uri not in old.namespaces:
        return []
    gained = after.get(uri, 0) - before.get(uri, 0)
    if gained <= 0:
        return []
    return [
        MetadataDelta(
            "deprecations",
            verdict("deprecations_without_new_namespace"),
            old=str(before.get(uri, 0)),
            new=str(after.get(uri, 0)),
        )
    ]

def _metadata_conflicts(model: SemanticModel) -> dict[str, list[MetadataDelta]]:
    """Namespace and Model metadata two source documents declared differently (§11.2)."""
    namespaces: dict[str, list[Namespace]] = {}
    models: dict[str, list[ModelInfo]] = {}
    for document in model.documents:
        for namespace in document.namespaces:
            namespaces.setdefault(namespace.uri, []).append(namespace)
        for declaration in document.models:
            models.setdefault(declaration.namespace_uri, []).append(declaration)
    conflicts: dict[str, list[MetadataDelta]] = {}
    for uri, seen in sorted(namespaces.items()):
        if len(seen) < 2:
            continue
        for attribute, label in _CONFLICT_ATTRIBUTES.items():
            claims = [
                declared
                for namespace in seen
                if (declared := getattr(namespace, attribute))
            ]
            values = _distinct_claims(claims, numeric=attribute in _VERSION_ATTRIBUTES)
            if len(values) > 1:
                conflicts.setdefault(uri, []).append(
                    MetadataDelta(
                        attribute,
                        verdict("namespace_metadata_conflict"),
                        note=(
                            f"{label} of {uri} declared as {' and '.join(values)} across "
                            "documents; the merge kept one"
                        ),
                    )
                )
    for uri, declarations in sorted(models.items()):
        if len(declarations) < 2:
            continue
        values = sorted(
            {
                spelled
                for entry in declarations
                if (spelled := _spell_model(entry))
            }
        )
        if len(values) > 1:
            conflicts.setdefault(uri, []).append(
                MetadataDelta(
                    "model",
                    verdict("namespace_model_precedence"),
                    note=(
                        f"Model of {uri} declared as {' and '.join(values)} across documents; "
                        "the entry carrying a version wins"
                    ),
                )
            )
    return conflicts

def _distinct_claims(values: Sequence[str], *, numeric: bool) -> list[str]:
    """Metadata spellings that state *different* claims, one representative each.

    Version fields are deduplicated per release rather than per spelling: ``1.04.0`` and
    ``1.4.0`` are one release written twice (§11.1, Annex F.2), so documents that disagree only
    about the spelling declare the same claim and do not conflict.
    """
    if not numeric:
        return sorted(set(values))
    per_release: dict[str, list[str]] = {}
    for value in values:
        per_release.setdefault(canonical(value) or value, []).append(value)
    return sorted(min(group) for group in per_release.values())

def _spell_model(entry: ModelInfo) -> str:
    parts = [entry.namespace_uri]
    if entry.version:
        parts.append(f"Version {entry.version}")
    if entry.publication_date:
        parts.append(f"PublicationDate {entry.publication_date}")
    if entry.model_version:
        parts.append(f"ModelVersion {entry.model_version}")
    if entry.required_models:
        parts.append(f"RequiredModel {_joined(entry.required_models)}")
    if entry.access_restrictions not in (None, 0):
        parts.append(f"AccessRestrictions {entry.access_restrictions}")
    if entry.role_permissions:
        permissions = sorted(
            f"{item.role_id.as_xml()}:{item.permissions}" for item in entry.role_permissions
        )
        parts.append(f"RolePermissions {_joined(permissions)}")
    return ", ".join(parts)

def _namespace_totals(model: SemanticModel) -> dict[str, NamespaceTotals]:
    totals: dict[str, NamespaceTotals] = {}
    for node in model.iter_nodes():
        current = totals.get(node.node_id.namespace, NamespaceTotals())
        totals[node.node_id.namespace] = NamespaceTotals(
            nodes=current.nodes + 1,
            references=current.references + len(node.references),
            datatypes=current.datatypes + (1 if node.node_class is NodeClass.DATA_TYPE else 0),
        )
    return totals

