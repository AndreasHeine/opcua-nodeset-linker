"""Opt-in, conservative checks of instance hierarchies against type declarations.

This is not a server certification test. A NodeSet can be a partial address-space
snapshot, and the checks deliberately report unknown information rather than invent it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum

from nodeset_linker.graph.engine import forward_subtype_declarations
from nodeset_linker.models.identifiers import UA_NAMESPACE_URI, ExpandedNodeId, NodeId
from nodeset_linker.models.node import Reference, UANode
from nodeset_linker.models.node_class import MODELLING_RULE_TIGHTENING, ModellingRule, NodeClass
from nodeset_linker.parser.nodeset import STANDARD_REFERENCE_TYPE_IDS
from nodeset_linker.repository.model import SemanticModel


def _ua(number: int) -> ExpandedNodeId:
    return ExpandedNodeId(NodeId.numeric_id(number), UA_NAMESPACE_URI)


# The standard hierarchy needed for common hierarchical references. Other reference
# types are resolved from the loaded model; missing definitions remain unknown.
_STANDARD_BASES = {
    _ua(32): _ua(31),
    _ua(33): _ua(31),
    _ua(34): _ua(33),
    _ua(35): _ua(33),
    _ua(36): _ua(33),
    _ua(37): _ua(32),
    _ua(38): _ua(32),
    _ua(39): _ua(32),
    _ua(40): _ua(32),
    _ua(41): _ua(32),
    _ua(44): _ua(34),
    _ua(45): _ua(34),
    _ua(46): _ua(44),
    _ua(47): _ua(44),
    _ua(48): _ua(36),
    _ua(49): _ua(47),
}
_HIERARCHICAL = _ua(33)
_NON_HIERARCHICAL = _ua(32)
_MAX_DECLARATION_PATHS = 50_000
_MAX_NESTED_INSTANCES = 50_000
#: NodeClasses that can serve as the TypeDefinitionNode of an InstanceDeclaration
#: (OPC 10000-3 §6.4.4.3).  DataType/ReferenceType declarations are not instantiation
#: targets for instance children.
_TYPE_NODE_CLASSES = frozenset(
    {NodeClass.OBJECT_TYPE, NodeClass.VARIABLE_TYPE, NodeClass.INTERFACE}
)


class Match(Enum):
    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class InstanceFinding:
    code: str
    message: str
    instance: ExpandedNodeId
    declaration: ExpandedNodeId | None = None
    path: tuple[str, ...] = ()


@dataclass(slots=True)
class InstanceValidationReport:
    """Violations and checks that cannot be decided from the supplied model."""

    errors: list[InstanceFinding] = field(default_factory=list)
    indeterminate: list[InstanceFinding] = field(default_factory=list)
    instances_checked: int = 0
    checked: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def complete(self) -> bool:
        """Whether every attempted check was decided, not a full conformance claim."""
        return not self.indeterminate


@dataclass(frozen=True, slots=True)
class _Edge:
    target: ExpandedNodeId
    reference_type: ExpandedNodeId | None


@dataclass(slots=True)
class _Declaration:
    node: UANode
    references: set[ExpandedNodeId | None] = field(default_factory=set)


# A path is a tuple of namespace URI/name pairs, not NodeIds or document indexes.
_Name = tuple[str, str]
_Path = tuple[_Name, ...]


def _name(node: UANode) -> _Name:
    return (node.browse_name.namespace_uri or UA_NAMESPACE_URI, node.browse_name.name)


def _ref_type(ref: Reference) -> ExpandedNodeId | None:
    # Names are useful for synthetic models and alias-less documents, but never override
    # an explicitly resolved identifier (which may be a vendor reference type).
    if ref.reference_type is not None:
        return ref.reference_type
    number = STANDARD_REFERENCE_TYPE_IDS.get(ref.type_name)
    return _ua(number) if number is not None else None


class InstanceValidator:
    """Check selected Object/Variable roots without changing the model or export checks."""

    def __init__(self, model: SemanticModel, *, assume_complete: bool = False) -> None:
        self.model = model
        self.assume_complete = assume_complete
        self._bases = forward_subtype_declarations(model)
        self._edges: dict[ExpandedNodeId, set[_Edge]] = defaultdict(set)
        self._hierarchies: dict[ExpandedNodeId, tuple[dict[_Path, _Declaration], list[str]]] = {}
        self.report = InstanceValidationReport()
        for node in model.iter_nodes():
            for ref in node.references:
                source, target = (
                    (node.node_id, ref.target) if ref.is_forward else (ref.target, node.node_id)
                )
                self._edges[source].add(_Edge(target, _ref_type(ref)))
        # Reverse index: which nodes reference a given node, and over which edge.  Used to
        # decide whether an instance is itself used as an InstanceDeclaration (§6.4.4.3).
        self._incoming: dict[ExpandedNodeId, list[tuple[ExpandedNodeId, _Edge]]] = defaultdict(list)
        for source, edges in self._edges.items():
            for edge in edges:
                self._incoming[edge.target].append((source, edge))

    def _subtype(self, actual: ExpandedNodeId, expected: ExpandedNodeId) -> Match:
        if actual == expected:
            return Match.YES
        pending = [actual]
        seen: set[ExpandedNodeId] = set()
        incomplete = False
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            if current == expected:
                return Match.YES
            node = self.model.get(current)
            bases = list(self._bases.get(current, ()))
            if node is not None:
                bases.extend(
                    r.target
                    for r in node.references
                    if r.type_name == "HasSubtype" and not r.is_forward
                )
            if current in _STANDARD_BASES:
                bases.append(_STANDARD_BASES[current])
            elif node is None and current != _ua(31):
                incomplete = True
            pending.extend(bases)
        return Match.UNKNOWN if incomplete else Match.NO

    def _hierarchical(self, ref_type: ExpandedNodeId | None) -> Match:
        if ref_type is None:
            return Match.UNKNOWN
        result = self._subtype(ref_type, _HIERARCHICAL)
        if result is Match.YES:
            return result
        if self._subtype(ref_type, _NON_HIERARCHICAL) is Match.YES:
            return Match.NO
        return Match.UNKNOWN

    def _base_order(self, type_id: ExpandedNodeId) -> tuple[list[UANode], list[str]]:
        order: list[UANode] = []
        issues: list[str] = []
        done: set[ExpandedNodeId] = set()
        active: set[ExpandedNodeId] = set()

        pending = [(type_id, False)]
        while pending:
            current, leaving = pending.pop()
            if leaving:
                active.discard(current)
                done.add(current)
                node = self.model.get(current)
                if node is not None:
                    order.append(node)
                continue
            if current in active:
                issues.append(f"cycle in type hierarchy at {current.as_xml()}")
                continue
            if current in done:
                continue
            node = self.model.get(current)
            if node is None:
                issues.append(f"type definition or base {current.as_xml()} is not loaded")
                continue
            if node.node_class not in {NodeClass.OBJECT_TYPE, NodeClass.VARIABLE_TYPE}:
                issues.append(f"{current.as_xml()} is not an ObjectType or VariableType")
                continue
            active.add(current)
            bases = list(self._bases.get(current, ()))
            bases.extend(
                r.target
                for r in node.references
                if r.type_name == "HasSubtype" and not r.is_forward
            )
            if len(set(bases)) > 1:
                issues.append(f"multiple bases of {current.as_xml()} cannot be merged reliably")
            pending.append((current, True))
            pending.extend(
                (base, False) for base in sorted(set(bases), key=lambda x: x.as_xml(), reverse=True)
            )
        return order, issues

    def _declarations(self, type_id: ExpandedNodeId) -> tuple[dict[_Path, _Declaration], list[str]]:
        if type_id in self._hierarchies:
            return self._hierarchies[type_id]
        order, issues = self._base_order(type_id)
        paths: dict[_Path, _Declaration] = {}
        processed = 0
        for type_node in order:
            local_paths: dict[_Path, ExpandedNodeId] = {}
            visited: set[tuple[ExpandedNodeId, _Path]] = set()
            pending: list[tuple[ExpandedNodeId, _Path, frozenset[ExpandedNodeId]]] = [
                (type_node.node_id, (), frozenset({type_node.node_id}))
            ]
            while pending:
                parent, path, ancestors = pending.pop()
                if (parent, path) in visited:
                    continue
                visited.add((parent, path))
                processed += 1
                if processed > _MAX_DECLARATION_PATHS:
                    issues.append("declaration hierarchy exceeds the traversal limit")
                    result = (paths, list(dict.fromkeys(issues)))
                    self._hierarchies[type_id] = result
                    return result
                for edge in sorted(
                    self._edges.get(parent, ()),
                    key=lambda e: (e.target.as_xml(), str(e.reference_type)),
                ):
                    if edge.reference_type == _ua(45):
                        continue  # HasSubtype is not a declaration child.
                    relation = self._hierarchical(edge.reference_type)
                    if relation is Match.NO:
                        continue
                    child = self.model.get(edge.target)
                    if child is None:
                        issues.append(f"declaration target {edge.target.as_xml()} is not loaded")
                        continue
                    if relation is Match.UNKNOWN:
                        # Only edges to possible declarations can change the hierarchy.
                        if child.modelling_rule is not ModellingRule.NO_RULE or any(
                            _ref_type(ref) == _ua(37) for ref in child.references
                        ):
                            issues.append(
                                f"reference type to {child.node_id.as_xml()} is unresolved"
                            )
                        continue
                    if child.modelling_rule is ModellingRule.NO_RULE:
                        if any(_ref_type(r) == _ua(37) for r in child.references):
                            issues.append(f"unsupported modelling rule on {child.node_id.as_xml()}")
                        continue
                    child_path = (*path, _name(child))
                    existing = local_paths.get(child_path)
                    if existing is not None and existing != child.node_id:
                        issues.append(f"ambiguous declaration path for {child.node_id.as_xml()}")
                    local_paths[child_path] = child.node_id
                    previous = paths.get(child_path)
                    refs = set(previous.references) if previous is not None else set()
                    refs.update(
                        related.reference_type
                        for related in self._edges.get(parent, ())
                        if related.target == child.node_id and related.reference_type != _ua(45)
                    )
                    paths[child_path] = _Declaration(child, refs)
                    if child.modelling_rule in {
                        ModellingRule.OPTIONAL_PLACEHOLDER,
                        ModellingRule.MANDATORY_PLACEHOLDER,
                    }:
                        continue
                    if child.node_id in ancestors:
                        issues.append(f"recursive declaration at {child.node_id.as_xml()}")
                        continue
                    pending.append((child.node_id, child_path, ancestors | {child.node_id}))
        result = (paths, list(dict.fromkeys(issues)))
        self._hierarchies[type_id] = result
        return result

    def _finding(
        self,
        code: str,
        message: str,
        root: ExpandedNodeId,
        declaration: UANode | None = None,
        path: _Path = (),
        *,
        error: bool = False,
    ) -> None:
        finding = InstanceFinding(
            code,
            message,
            root,
            declaration.node_id if declaration else None,
            tuple(f"{uri}:{name}" for uri, name in path),
        )
        (self.report.errors if error else self.report.indeterminate).append(finding)

    def _compatibility(self, node: UANode, declaration: UANode, *, placeholder: bool) -> Match:
        if node.node_class is not declaration.node_class:
            return Match.NO
        if not placeholder and _name(node) != _name(declaration):
            return Match.NO
        if node.node_class is NodeClass.METHOD:
            return Match.YES
        if node.type_definition is None or declaration.type_definition is None:
            return Match.UNKNOWN
        return self._subtype(node.type_definition, declaration.type_definition)

    def _candidates(
        self, parent: ExpandedNodeId, declaration: _Declaration, placeholder: bool
    ) -> tuple[list[UANode], bool, bool]:
        by_target: dict[ExpandedNodeId, list[ExpandedNodeId | None]] = defaultdict(list)
        for edge in self._edges.get(parent, ()):
            if edge.reference_type != _ua(45):
                by_target[edge.target].append(edge.reference_type)
        matches: list[UANode] = []
        unknown = False
        incompatible = False
        for target, actual_refs in by_target.items():
            hierarchy = [self._hierarchical(ref) for ref in actual_refs]
            if all(result is Match.NO for result in hierarchy):
                continue
            node = self.model.get(target)
            if node is None:
                unknown = True
                continue
            if not placeholder and _name(node) != _name(declaration.node):
                continue
            compatibility = self._compatibility(node, declaration.node, placeholder=placeholder)
            if compatibility is Match.NO and placeholder:
                continue
            requirements: list[Match] = []
            for required in declaration.references:
                comparisons = [
                    self._subtype(actual, required)
                    if actual is not None and required is not None
                    else Match.UNKNOWN
                    for actual in actual_refs
                ]
                requirements.append(
                    Match.YES
                    if Match.YES in comparisons
                    else Match.UNKNOWN
                    if Match.UNKNOWN in comparisons
                    else Match.NO
                )
            if compatibility is Match.NO or Match.NO in requirements:
                if not placeholder:
                    if Match.YES in hierarchy:
                        incompatible = True
                    else:
                        unknown = True
                continue
            if compatibility is Match.UNKNOWN or Match.UNKNOWN in requirements:
                unknown = True
            else:
                matches.append(node)
        return matches, unknown, incompatible

    def _nested_instances(self, roots: list[ExpandedNodeId]) -> list[ExpandedNodeId]:
        """Follow known hierarchical references, never assuming an unknown edge is safe."""
        selected = list(roots)
        seen = set(roots)
        pending = list(roots)
        while pending:
            parent = pending.pop()
            owner = self.model.get(parent)
            if owner is None or owner.node_class not in {NodeClass.OBJECT, NodeClass.VARIABLE}:
                continue
            by_target: dict[ExpandedNodeId, set[ExpandedNodeId | None]] = defaultdict(set)
            for edge in self._edges.get(parent, ()):
                if edge.reference_type != _ua(45) and edge.target not in seen:
                    by_target[edge.target].add(edge.reference_type)
            for target, refs in sorted(by_target.items(), key=lambda item: item[0].as_xml()):
                relations = {self._hierarchical(ref) for ref in refs}
                if relations == {Match.NO}:
                    continue
                child = self.model.get(target)
                if child is None:
                    self._finding(
                        "INSTANCE_NESTED_TARGET_UNRESOLVED",
                        f"possible hierarchical child {target.as_xml()} is not loaded",
                        parent,
                    )
                    continue
                if child.node_class not in {NodeClass.OBJECT, NodeClass.VARIABLE}:
                    continue
                if Match.YES not in relations:
                    self._finding(
                        "INSTANCE_NESTED_REFERENCE_UNKNOWN",
                        f"cannot determine whether {target.as_xml()} is a hierarchical child",
                        parent,
                    )
                    continue
                if child.modelling_rule is not ModellingRule.NO_RULE or any(
                    _ref_type(ref) == _ua(37) for ref in child.references
                ):
                    self._finding(
                        "INSTANCE_NESTED_DECLARATION_AMBIGUOUS",
                        f"{target.as_xml()} has a modelling rule and may be a declaration; "
                        "select it explicitly to check it",
                        parent,
                    )
                    continue
                if len(seen) >= _MAX_NESTED_INSTANCES:
                    self._finding(
                        "INSTANCE_NESTED_LIMIT", "nested-instance traversal limit reached", parent
                    )
                    return selected
                seen.add(target)
                selected.append(target)
                pending.append(target)
        return selected

    def _declaration_use(self, root: ExpandedNodeId) -> Match:
        """Whether *root* is used as an InstanceDeclaration of a TypeDefinitionNode.

        YES — a definitely-hierarchical reference originates from a loaded type node, so
        OPC 10000-3 §6.4.4.3 Case 2 governs its children's ModellingRules.
        NO — every incoming hierarchical edge comes from an instance or is definitely
        non-hierarchical, so *root* is an ordinary instance (Case 1, any rule allowed).
        UNKNOWN — an incoming edge could originate from a type node but cannot be decided
        (unresolved source or reference type); the Case 2 question stays open.
        """
        uncertain = False
        for source, edge in self._incoming.get(root, ()):
            src = self.model.get(source)
            if src is None:
                uncertain = True  # An unloaded source might be a type node.
                continue
            if src.node_class not in _TYPE_NODE_CLASSES:
                continue  # An instance source never triggers Case 2.
            relation = self._hierarchical(edge.reference_type)
            if relation is Match.YES:
                return Match.YES
            if relation is Match.UNKNOWN:
                uncertain = True
        return Match.UNKNOWN if uncertain else Match.NO

    def _check_rule_retention(
        self,
        root: ExpandedNodeId,
        declaration: UANode,
        child: UANode,
        issues: list[str],
        path: _Path,
    ) -> None:
        """OPC 10000-3 §6.4.4.3 Case 2: an instance used as an InstanceDeclaration keeps
        or tightens (Table 21) the ModellingRule of the InstanceDeclaration its children
        are based on.

        A child whose rule is genuinely absent is not flagged: §6.4.4.3 Case 1 explicitly
        allows absent rules, the pinned official corpus itself drops rules on leaf
        declaration children, and a leaf's rule is inert — nothing instantiates from it.
        A vendor-defined rule (§6.4.4.1) is different: the parser keeps it as a
        ``HasModellingRule`` reference edge, so it is rule evidence Table 21 cannot judge
        and must stay indeterminate — the same treatment ``_declarations`` and
        ``_nested_instances`` give it.  Only an explicit contradiction of Table 21 is a
        violation; a rule Table 21 does not cover stays indeterminate instead of silently
        passing.
        """
        declared = declaration.modelling_rule
        if declared is ModellingRule.NO_RULE:
            return
        allowed = MODELLING_RULE_TIGHTENING.get(declared)
        if allowed is None:
            self._finding(
                "INSTANCE_MODELLING_RULE_INDETERMINATE",
                f"retention of {declared.value} on {declaration.browse_name.name} is not "
                "covered by the supported Table 21",
                root,
                declaration,
                path,
            )
            return
        actual = child.modelling_rule
        if actual is ModellingRule.NO_RULE:
            if any(_ref_type(r) == _ua(37) for r in child.references):
                self._finding(
                    "INSTANCE_MODELLING_RULE_INDETERMINATE",
                    f"the rule of {child.browse_name.name} is a HasModellingRule reference "
                    "outside the standard rules; Table 21 does not cover it",
                    root,
                    declaration,
                    path,
                )
            return  # Genuinely absent rule: documented scoping limit, not a violation.
        if actual not in MODELLING_RULE_TIGHTENING:
            self._finding(
                "INSTANCE_MODELLING_RULE_INDETERMINATE",
                f"retention of {actual.value} on {child.browse_name.name} is not "
                "covered by the supported Table 21",
                root,
                declaration,
                path,
            )
            return
        if actual not in allowed:
            definite = self.assume_complete and not issues
            self._finding(
                "INSTANCE_MODELLING_RULE_VIOLATION"
                if definite
                else "INSTANCE_CHECK_INDETERMINATE",
                f"{actual.value} on {child.browse_name.name} cannot override "
                f"{declared.value} of its InstanceDeclaration; Table 21 tightens only",
                root,
                declaration,
                path,
                error=definite,
            )

    def validate(
        self, roots: Iterable[ExpandedNodeId], *, include_nested: bool = False
    ) -> InstanceValidationReport:
        self.report = InstanceValidationReport()
        selected = list(dict.fromkeys(roots))
        if include_nested:
            selected = self._nested_instances(selected)
        for root in selected:
            instance = self.model.get(root)
            if instance is None or instance.node_class not in {
                NodeClass.OBJECT,
                NodeClass.VARIABLE,
            }:
                self._finding(
                    "INSTANCE_ROOT_INVALID",
                    "selected root is not a loaded Object or Variable",
                    root,
                    error=True,
                )
                continue
            self.report.instances_checked += 1
            if instance.type_definition is None:
                self._finding(
                    "INSTANCE_TYPE_UNKNOWN", "instance has no resolvable type definition", root
                )
                continue
            declarations, issues = self._declarations(instance.type_definition)
            for issue in issues:
                self._finding("INSTANCE_HIERARCHY_INCOMPLETE", issue, root)
            # §6.4.4.3: only an instance that is itself used as an InstanceDeclaration
            # has its children's ModellingRules constrained (Case 2).  A normal instance
            # (Case 1) may carry any rule, so the rule-retention check stays gated on a
            # definite type-node reference; an undecided trigger is reported, not passed.
            use = self._declaration_use(root)
            if use is Match.UNKNOWN:
                self._finding(
                    "INSTANCE_DECLARATION_USE_UNKNOWN",
                    "cannot determine whether this instance is used as an "
                    "InstanceDeclaration, so its ModellingRule retention is not checked",
                    root,
                )
            children: dict[_Path, list[_Path]] = defaultdict(list)
            for path in declarations:
                children[path[:-1]].append(path)
            pending: list[tuple[ExpandedNodeId, _Path]] = [(root, ())]
            visited: set[tuple[ExpandedNodeId, _Path]] = set()
            while pending:
                parent, parent_path = pending.pop()
                if (parent, parent_path) in visited:
                    continue
                visited.add((parent, parent_path))
                for path in sorted(children.get(parent_path, ())):
                    decl = declarations[path]
                    node = decl.node
                    rule = node.modelling_rule
                    placeholder = node.node_class in {
                        NodeClass.OBJECT,
                        NodeClass.VARIABLE,
                    } and rule in {
                        ModellingRule.OPTIONAL_PLACEHOLDER,
                        ModellingRule.MANDATORY_PLACEHOLDER,
                    }
                    if placeholder and rule is ModellingRule.OPTIONAL_PLACEHOLDER:
                        continue
                    required = rule in {
                        ModellingRule.MANDATORY,
                        ModellingRule.MANDATORY_PLACEHOLDER,
                    }
                    matches, unknown, incompatible = self._candidates(parent, decl, placeholder)
                    self.report.checked += 1
                    if not matches and incompatible and not unknown:
                        definite = self.assume_complete and not issues
                        self._finding(
                            "INSTANCE_CHILD_INCOMPATIBLE"
                            if definite else "INSTANCE_CHECK_INDETERMINATE",
                            f"child at {parent.as_xml()} has an incompatible "
                            "class, type or reference",
                            root, node, path, error=definite,
                        )
                    elif not matches and (required or unknown):
                        definite = required and self.assume_complete and not unknown and not issues
                        message = (
                            "required child not found"
                            if definite
                            else "cannot determine whether a compatible child exists"
                        )
                        self._finding(
                            "INSTANCE_REQUIRED_MISSING"
                            if definite
                            else "INSTANCE_CHECK_INDETERMINATE",
                            f"{message} below {parent.as_xml()}",
                            root,
                            node,
                            path,
                            error=definite,
                        )
                    if (
                        node.node_class is NodeClass.METHOD
                        and rule in {ModellingRule.MANDATORY, ModellingRule.OPTIONAL}
                        and matches
                    ):
                        self._finding(
                            "INSTANCE_METHOD_ARGUMENTS_UNCHECKED",
                            "ordinary Method argument compatibility is not implemented",
                            root,
                            node,
                            path,
                        )
                    if use is Match.YES and not placeholder:
                        # §6.4.4.3 Case 2: matched children of an instance used as an
                        # InstanceDeclaration keep or tighten their declaration's rule.
                        # Placeholder contents fill a slot rather than instantiate a
                        # declaration, so they are out of scope for this rule.
                        for child in matches:
                            self._check_rule_retention(root, node, child, issues, path)
                    if not placeholder:
                        pending.extend((match.node_id, path) for match in matches)
        return self.report


def validate_instances(
    model: SemanticModel,
    roots: Iterable[ExpandedNodeId],
    *,
    assume_complete: bool = False,
    include_nested: bool = False,
) -> InstanceValidationReport:
    """Check selected instances and, optionally, reachable nested instances against their types."""
    return InstanceValidator(model, assume_complete=assume_complete).validate(
        roots, include_nested=include_nested
    )
