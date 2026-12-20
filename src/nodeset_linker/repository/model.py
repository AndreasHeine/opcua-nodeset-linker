"""Repository layer: the semantic information model, independent of documents.

Multiple NodeSet files are merged into one :class:`SemanticModel`.  Merge conflicts
are reported instead of silently overwritten, and cross-namespace references become
edges in the semantic graph — which is how cross-namespace dependencies are detected
automatically.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, is_dataclass, replace
from dataclasses import fields as dataclass_fields
from decimal import Decimal, InvalidOperation
from pathlib import Path

from nodeset_linker.models.identifiers import (
    UA_NAMESPACE_URI,
    ExpandedNodeId,
    NodeId,
    QualifiedName,
)
from nodeset_linker.models.namespace import DocumentInfo, ModelInfo, Namespace
from nodeset_linker.models.node import (
    FieldMetadata,
    LocalizedText,
    Reference,
    UANode,
    referenced_identifiers,
)
from nodeset_linker.models.node_class import NodeClass
from nodeset_linker.parser.nodeset import parse_nodeset
from nodeset_linker.utils.errors import ParseError
from nodeset_linker.utils.logging import LOGGER


class DuplicateNodeError(ParseError):
    """The same identifier appears in two source documents."""

    def __init__(
        self,
        node_id: ExpandedNodeId,
        paths: list[str],
        differences: tuple[str, ...] = (),
    ) -> None:
        detail = f"; differing fields: {', '.join(differences)}" if differences else ""
        super().__init__(f"duplicate node {node_id} in: {', '.join(paths)}{detail}")
        self.node_id = node_id
        self.paths = paths
        self.differences = differences


@dataclass(frozen=True, slots=True)
class MergeConflict:
    """Two documents declare the same identifier with *different* semantics.

    A merge that tolerates the conflict keeps the first declaration and records what was
    dropped, so a run can report the fact instead of aborting: the retained model is
    incomplete on purpose, and the reader has to know which document lost.
    """

    node_id: ExpandedNodeId
    #: The two documents whose declarations disagree, sorted.  Documents that declared the
    #: same semantics as the kept one are not named: they did not conflict.
    paths: tuple[str, ...]
    #: The document whose declaration was kept.
    kept_source: str
    #: The document whose declaration was dropped.
    rejected_source: str
    browse_name: str
    node_class: str
    differences: tuple[str, ...] = ()

    def describe(self) -> str:
        """One line naming the node, fields that differ, both documents, and which won."""
        label = self.browse_name or self.node_id.identifier.as_xml()
        changed = (
            f"; differing fields: {', '.join(self.differences)}" if self.differences else ""
        )
        return (
            f"{label} [{self.node_class}, {self.node_id.identifier.as_xml()}] is declared "
            f"inconsistent{changed} in {' and '.join(self.paths)}; kept {self.kept_source}, "
            f"dropped {self.rejected_source}"
        )


@dataclass(slots=True)
class SemanticModel:
    """The merged semantic information model — the single modelling truth."""

    nodes: dict[ExpandedNodeId, UANode] = field(default_factory=dict)
    namespaces: dict[str, Namespace] = field(default_factory=dict)
    documents: list[DocumentInfo] = field(default_factory=list)
    models: dict[str, ModelInfo] = field(default_factory=dict)
    #: Which document contributed each node — a merge conflict names these two paths.
    sources: dict[ExpandedNodeId, str] = field(default_factory=dict)
    #: Every document that declared each identifier, in the order they were read.  A tolerated
    #: re-declaration of the same semantics counts here too; only the conflicting pair is named
    #: in a :class:`MergeConflict`.
    declarations: dict[ExpandedNodeId, list[str]] = field(default_factory=dict)
    #: Conflicts a tolerant merge kept going through (`load_nodesets(tolerate_duplicates=True)`).
    conflicts: list[MergeConflict] = field(default_factory=list)

    def _declared_by(self, node_id: ExpandedNodeId, source: str) -> None:
        """Record that ``source`` declares ``node_id`` — including tolerated duplicates."""
        declared = self.declarations.setdefault(node_id, [])
        if source not in declared:
            declared.append(source)

    def add(self, node: UANode, source: str, *, tolerate: bool = False) -> None:
        """Add a node; the same identifier in two documents is a merge conflict.

        Repeated *identical* definitions are tolerated (a companion specification may
        re-declare an OPC UA base node), because they describe the same semantics.  A
        *different* declaration raises :class:`DuplicateNodeError` unless ``tolerate`` is set,
        which keeps the first declaration and records a :class:`MergeConflict` instead — a
        release review should still see the conflict, it must not lose the whole diff to it.
        Both names report exactly the documents that declared this identifier, never a document
        that merely took part in the same merge.
        """
        existing = self.nodes.get(node.node_id)
        if existing is not None:
            self._declared_by(node.node_id, source)
            if _same_semantics(existing, node):
                return
            differences = _semantic_differences(existing, node)
            declared = self.declarations[node.node_id]
            kept_source = self.sources.get(node.node_id) or next(
                (path for path in declared if path != source), source
            )
            paths = tuple(sorted({kept_source, source}))
            if tolerate:
                conflict = MergeConflict(
                    node_id=node.node_id,
                    paths=paths,
                    kept_source=kept_source,
                    rejected_source=source,
                    browse_name=existing.browse_name.name,
                    node_class=existing.node_class.value,
                    differences=differences,
                )
                LOGGER.warning(
                    "keeping the first declaration of %s; %s is re-declared in %s "
                    "with differences in %s",
                    conflict.node_id.as_xml(),
                    conflict.node_class,
                    conflict.rejected_source,
                    ", ".join(conflict.differences),
                )
                self.conflicts.append(conflict)
                return
            raise DuplicateNodeError(node.node_id, list(paths), differences)
        self.nodes[node.node_id] = node
        self.sources[node.node_id] = source
        self.declarations[node.node_id] = [source]

    def iter_nodes(self) -> Iterator[UANode]:
        """Iterate every node of the merged model."""
        return iter(self.nodes.values())

    def nodes_in_namespace(self, namespace_uri: str) -> Iterator[UANode]:
        return (node for node in self.iter_nodes() if node.node_id.namespace == namespace_uri)

    def get(self, node_id: ExpandedNodeId) -> UANode | None:
        return self.nodes.get(node_id)

    def find_by_browse_name(self, name: str) -> list[UANode]:
        return [node for node in self.iter_nodes() if node.browse_name.name == name]

    def find_by_display_name(self, name: str) -> list[UANode]:
        return [node for node in self.iter_nodes() if node.display_name == name]

    def referenced_namespaces(self) -> set[str]:
        """Every namespace referenced by any node, including foreign ones."""
        found = {node.node_id.namespace for node in self.iter_nodes()}
        found.update(
            ref.target.namespace for node in self.iter_nodes() for ref in node.references
        )
        found.update(
            permission.role_id.namespace
            for info in self.models.values()
            for permission in info.role_permissions
        )
        return found

    def unresolved_targets(self) -> list[tuple[ExpandedNodeId, ExpandedNodeId]]:
        """(source, missing target) pairs — references pointing outside the model."""
        missing: list[tuple[ExpandedNodeId, ExpandedNodeId]] = []
        for node in self.iter_nodes():
            for ref in node.references:
                if ref.target not in self.nodes:
                    missing.append((node.node_id, ref.target))
            for permission in node.role_permissions:
                if permission.role_id not in self.nodes:
                    missing.append((node.node_id, permission.role_id))
        return missing

    def node_count(self) -> int:
        return len(self.nodes)

    def namespace_dependencies(
        self, retained: set[ExpandedNodeId]
    ) -> dict[str, list[str]]:
        """Direct namespace uses in serialized identifiers and qualified browse names.

        Includes external targets, but neither transitive closure nor unused model-header
        requirements. Edges describe usage, including inverse references, not load order.
        """
        dependencies: dict[str, set[str]] = {}
        for node in self.iter_nodes():
            if node.node_id not in retained:
                continue
            owner = node.node_id.namespace
            used = dependencies.setdefault(owner, set())
            used.update(identifier.namespace for identifier in referenced_identifiers(node))
            if node.browse_name.namespace_uri:
                used.add(node.browse_name.namespace_uri)
            used.discard(owner)
        retained_namespaces = {node_id.namespace for node_id in retained}
        for owner, info in self.models.items():
            if owner not in retained_namespaces:
                continue
            used = dependencies.setdefault(owner, set())
            used.update(permission.role_id.namespace for permission in info.role_permissions)
            used.discard(owner)
        return {uri: sorted(used) for uri, used in sorted(dependencies.items())}


def load_nodesets(
    paths: Sequence[Path | str],
    *,
    tolerate_duplicates: bool = False,
    stream: bool = False,
    cap: int | None = None,
) -> SemanticModel:
    """Load and merge NodeSet files into one semantic model.

    ``tolerate_duplicates`` is the graceful form a release review needs: an inconsistent
    re-declaration of one identifier no longer aborts the whole run, it keeps the first
    declaration and lands in :attr:`SemanticModel.conflicts`, which the diff reports as an
    advisory finding.  A reduction does *not* use it — exporting from a model that silently
    dropped a declaration would publish a model nobody declared.

    ``stream=True`` reads each file incrementally, so a large NodeSet costs the nodes it declares
    rather than a DOM tree on top of them.  ``cap`` is the byte limit enforced while reading.
    """
    model = SemanticModel()
    for path in paths:
        nodes, info = parse_nodeset(path, stream=stream, cap=cap)
        for namespace in info.namespaces:
            known = model.namespaces.get(namespace.uri)
            if known is None:
                model.namespaces[namespace.uri] = namespace
            else:
                model.namespaces[namespace.uri] = _merge_namespace(known, namespace)
        for node in nodes:
            model.add(node, info.source_path, tolerate=tolerate_duplicates)
        for declared in info.models:
            known_model = model.models.get(declared.namespace_uri)
            if known_model is None or declared.version:
                model.models[declared.namespace_uri] = declared
        model.documents.append(info)
    resolve_reference_types(model)
    return model


def subset_model(
    model: SemanticModel, keep: set[ExpandedNodeId], external: frozenset[str] = frozenset()
) -> SemanticModel:
    """The model containing only the nodes that are shipped — what validation checks.

    One helper for every layer that needs a reduced model: the pipeline validates it before
    exporting, the exporter serialises it, and a split export validates each namespace file.
    Nodes of an ``external`` model are never part of the subset, because the output states that
    dependency in its header instead of declaring it (§11.2).
    """
    subset = SemanticModel(
        namespaces=dict(model.namespaces),
        documents=list(model.documents),
        models=dict(model.models),
    )
    subset.nodes = {
        node_id: node
        for node_id, node in model.nodes.items()
        if node_id in keep and node_id.namespace not in external
    }
    return subset


def build_model(
    nodes: list[UANode], namespaces: dict[str, Namespace] | None = None
) -> SemanticModel:
    """Build a semantic model from domain objects (used by tests and embedders)."""
    model = SemanticModel(namespaces=dict(namespaces or {}))
    for node in nodes:
        model.nodes[node.node_id] = node
    resolve_reference_types(model)
    return model


def _merge_namespace(known: Namespace, incoming: Namespace) -> Namespace:
    """Keep the richest declaration of a namespace seen across documents."""
    return Namespace(
        uri=known.uri,
        alias=incoming.alias or known.alias,
        index_in_document=known.index_in_document,
        version=incoming.version or known.version,
        publication_date=incoming.publication_date or known.publication_date,
        xml_schema_uri=incoming.xml_schema_uri or known.xml_schema_uri,
        model_version=incoming.model_version or known.model_version,
    )


def resolve_reference_types(model: SemanticModel) -> int:
    """Fill the reference type name or id that a source document left out.

    Alias-less documents name references but carry no identifier; documents that write
    identifiers only give no name.  Once every document is merged, both sides can be
    completed from the reference type declarations themselves.
    """
    names_by_id = {
        node.node_id: node.browse_name.name
        for node in model.iter_nodes()
        if node.node_class is NodeClass.REFERENCE_TYPE
    }
    ids_by_name: dict[str, set[ExpandedNodeId]] = {}
    for node_id, name in names_by_id.items():
        ids_by_name.setdefault(name, set()).add(node_id)
    ambiguous_names: set[str] = set()
    changed = 0
    for node_id, node in list(model.nodes.items()):
        rebuilt: list[Reference] = []
        dirty = False
        for ref in node.references:
            name = ref.type_name
            reference_type = ref.reference_type
            if not name and reference_type is not None:
                name = names_by_id.get(reference_type, "")
                if name:
                    dirty = True
            elif reference_type is None and name:
                candidates = ids_by_name.get(name, set())
                if len(candidates) == 1:
                    reference_type = next(iter(candidates))
                    dirty = True
                elif len(candidates) > 1 and name not in ambiguous_names:
                    ambiguous_names.add(name)
                    candidate_ids = ", ".join(
                        candidate.as_xml()
                        for candidate in sorted(candidates, key=ExpandedNodeId.as_xml)
                    )
                    LOGGER.warning(
                        "cannot resolve reference type name %r on node %s: ambiguous among %s",
                        name,
                        node_id.as_xml(),
                        candidate_ids,
                    )
            rebuilt.append(replace(ref, type_name=name, reference_type=reference_type))
        if dirty:
            model.nodes[node_id] = node.with_references(tuple(rebuilt))
            changed += 1
    return changed


_BASE_DATA_TYPE = ExpandedNodeId.local(NodeId.numeric_id(24), UA_NAMESPACE_URI)
_MISSING = object()
_COMMON_ATTRIBUTE_DEFAULTS: dict[str, object] = {
    "WriteMask": 0,
    "UserWriteMask": 0,
    "HasNoPermissions": False,
    "ReleaseStatus": "Released",
}
_BOOLEAN_ATTRIBUTES = frozenset(
    {
        "HasNoPermissions",
        "DesignToolOnly",
        "Historizing",
        "Executable",
        "UserExecutable",
        "Symmetric",
        "ContainsNoLoops",
    }
)
_INTEGER_ATTRIBUTES = frozenset(
    {
        "WriteMask",
        "UserWriteMask",
        "AccessRestrictions",
        "EventNotifier",
        "AccessLevel",
        "UserAccessLevel",
    }
)
_FIELD_LABELS = {
    "node_class": "NodeClass",
    "role": "semantic role",
    "browse_name": "BrowseName",
    "display_name": "DisplayName",
    "display_names": "localized DisplayNames",
    "description": "Description",
    "descriptions": "localized Descriptions",
    "references": "References",
    "modelling_rule": "ModellingRule",
    "is_abstract": "IsAbstract",
    "attributes": "Attributes",
    "symbolic_name": "SymbolicName",
    "parent_node_id": "ParentNodeId",
    "method_declaration_id": "MethodDeclarationId",
    "categories": "Categories",
    "documentation": "Documentation",
    "value_xml": "Value",
    "value_dependencies": "Value dependencies",
    "extensions_xml": "Extensions",
    "role_permissions_xml": "RolePermissions XML",
    "role_permissions": "RolePermissions",
    "inverse_name": "InverseName",
    "inverse_names": "localized InverseNames",
    "translations_xml": "Translations",
    "data_type": "DataType",
    "value_rank": "ValueRank",
    "array_dimensions": "ArrayDimensions",
    "definition": "DataTypeDefinition",
    "is_encoding": "encoding role",
}


def _same_semantics(a: UANode, b: UANode) -> bool:
    """Whether every semantic field of two declarations is equivalent.

    NodeId is already the repository key. Document-local namespace indexes are discarded in
    favor of their resolved URIs, and XML attributes already represented by typed fields are
    compared through those fields instead of their raw spellings.
    """
    return not _semantic_differences(a, b)


def _semantic_differences(a: UANode, b: UANode) -> tuple[str, ...]:
    """Return field-level differences without treating source-document indexes as identity.

    Opaque pass-through XML fragments (extensions, permissions and translations) are compared
    conservatively as stored. Lexical-only changes there can therefore be reported as conflicts;
    they are never silently discarded.
    """
    names = dict.fromkeys(
        [field.name for field in dataclass_fields(a)]
        + [field.name for field in dataclass_fields(b)]
    )
    differences: list[str] = []
    for name in names:
        if name in {"node_id", "value_semantics_key"}:
            continue
        if (
            name in {"value_dependencies", "value_identifiers", "value_qualified_names"}
            and a.value_semantics_key is not None
            and b.value_semantics_key is not None
        ):
            continue
        if name == "role_permissions_xml" and (
            (a.role_permissions or not a.role_permissions_xml)
            and (b.role_permissions or not b.role_permissions_xml)
        ):
            continue
        if name == "attributes":
            left_attributes = dict(_semantic_attributes(a))
            right_attributes = dict(_semantic_attributes(b))
            for attribute in sorted(set(left_attributes) | set(right_attributes)):
                if left_attributes.get(attribute, _MISSING) != right_attributes.get(
                    attribute, _MISSING
                ):
                    differences.append(f"Attribute {attribute}")
            continue
        left: object
        right: object
        if name == "value_xml":
            if a.value_semantics_key is not None and b.value_semantics_key is not None:
                left = ("parsed", a.value_semantics_key)
                right = ("parsed", b.value_semantics_key)
            else:
                left = ("serialized", a.value_xml)
                right = ("serialized", b.value_xml)
        else:
            left = _semantic_field_value(a, name)
            right = _semantic_field_value(b, name)
        if left != right:
            differences.append(_FIELD_LABELS.get(name, name))
    return tuple(differences)


def _canonical_attribute_value(name: str, value: str) -> object:
    """Normalize XML lexical forms for standard scalar attributes during duplicate checks."""
    if name in _BOOLEAN_ATTRIBUTES:
        lowered = value.lower()
        if lowered in {"true", "1"}:
            return True
        if lowered in {"false", "0"}:
            return False
    if name in _INTEGER_ATTRIBUTES:
        try:
            return int(value)
        except ValueError:
            pass
    if name == "ArrayDimensions":
        try:
            return tuple(int(part) for part in value.split(",") if part)
        except ValueError:
            pass
    if name == "MinimumSamplingInterval":
        try:
            number = Decimal(value)
        except (InvalidOperation, ValueError):
            pass
        else:
            if number.is_nan():
                return ("NaN", number.is_signed())
            if number.is_infinite():
                return "-INF" if number.is_signed() else "INF"
            return number
    return value


def _semantic_nested_value(value: object) -> object:
    """Normalize dataclass members used by definitions and localized text collections."""
    if isinstance(value, ExpandedNodeId):
        return value
    if isinstance(value, QualifiedName):
        return value.name, value.namespace_uri or UA_NAMESPACE_URI
    if isinstance(value, LocalizedText):
        return value.text, value.locale or ""
    if isinstance(value, FieldMetadata):
        dimensions = _canonical_attribute_value(
            "ArrayDimensions", ",".join(value.array_dimensions)
        )
        return (
            value.symbolic_name,
            -1 if value.value_rank is None else value.value_rank,
            dimensions,
            0 if value.max_string_length is None else value.max_string_length,
            value.allow_sub_types,
            -1 if value.value is None else value.value,
            value.is_optional,
        )
    if isinstance(value, tuple):
        return tuple(_semantic_nested_value(item) for item in value)
    if isinstance(value, list):
        return tuple(_semantic_nested_value(item) for item in value)
    if is_dataclass(value):
        return (
            type(value).__name__,
            tuple(
                (field.name, _semantic_nested_value(getattr(value, field.name)))
                for field in dataclass_fields(value)
                if field.compare
            ),
        )
    return value


def _semantic_attributes(node: UANode) -> tuple[tuple[str, object], ...]:
    """Attributes not represented by typed fields, including their schema defaults."""
    represented = {
        "NodeId",
        "BrowseName",
        "SymbolicName",
        "IsAbstract",
        "ParentNodeId",
        "MethodDeclarationId",
    }
    if node.node_class in {NodeClass.VARIABLE, NodeClass.VARIABLE_TYPE}:
        represented.update({"DataType", "ValueRank", "ArrayDimensions"})
    values: dict[str, object] = {
        key: _canonical_attribute_value(key, value)
        for key, value in node.attributes.items()
        if key not in represented
    }
    defaults = dict(_COMMON_ATTRIBUTE_DEFAULTS)
    if node.node_class in {
        NodeClass.OBJECT,
        NodeClass.VARIABLE,
        NodeClass.METHOD,
        NodeClass.VIEW,
    }:
        defaults["DesignToolOnly"] = False
    if node.node_class in {NodeClass.OBJECT, NodeClass.VIEW}:
        defaults["EventNotifier"] = 0
    if node.node_class is NodeClass.VARIABLE:
        defaults.update(
            {
                "AccessLevel": 1,
                "UserAccessLevel": 1,
                "MinimumSamplingInterval": Decimal(0),
                "Historizing": False,
            }
        )
    if node.node_class is NodeClass.METHOD:
        defaults.update({"Executable": True, "UserExecutable": True})
    if node.node_class is NodeClass.VIEW:
        defaults["ContainsNoLoops"] = False
    if node.node_class is NodeClass.DATA_TYPE:
        defaults["Purpose"] = "Normal"
    if node.node_class is NodeClass.REFERENCE_TYPE:
        defaults["Symmetric"] = False
    for key, value in defaults.items():
        values.setdefault(key, value)
    return tuple(sorted(values.items()))


def _semantic_field_value(node: UANode, name: str) -> object:
    """Normalize source-local details and schema defaults for one dataclass field."""
    if name in {"definition", "display_names", "descriptions", "inverse_names"}:
        return _semantic_nested_value(getattr(node, name, _MISSING))
    if name == "browse_name":
        browse_name = node.browse_name
        return browse_name.name, browse_name.namespace_uri or UA_NAMESPACE_URI
    if name == "references":
        return Counter(
            (
                ("id", reference.reference_type)
                if reference.reference_type is not None
                else ("name", reference.type_name),
                reference.target,
                reference.is_forward,
            )
            for reference in node.references
        )
    if name == "attributes":
        return _semantic_attributes(node)
    if name in {"value_dependencies", "value_identifiers"}:
        return tuple(identifier for _source_spelling, identifier in getattr(node, name))
    if name == "value_qualified_names":
        return tuple(uri for _source_index, uri in node.value_qualified_names)
    if name == "data_type" and node.node_class in {
        NodeClass.VARIABLE,
        NodeClass.VARIABLE_TYPE,
    }:
        data_type = getattr(node, name, _MISSING)
        return _BASE_DATA_TYPE if data_type is None else data_type
    if name == "value_rank" and node.node_class in {
        NodeClass.VARIABLE,
        NodeClass.VARIABLE_TYPE,
    }:
        value_rank = getattr(node, name, _MISSING)
        return -1 if value_rank is None else value_rank
    return getattr(node, name, _MISSING)
