"""Semantic diff: compare two information models, not two XML files.

The diff reads the semantic model objects produced by the repository layer and reports
what changed in the *information model*: added and removed nodes, changed references,
changed type definitions, namespace totals and namespace release metadata (§11.1, §11.2,
§11.3), dependency impact and whether a change is breaking.  XML ordering, formatting,
whitespace and ``NamespaceIndex`` never reach the comparison — identity is
``(namespaceUri, identifier, serverUri)``.
"""

from __future__ import annotations

from nodeset_linker.diff.api import DiffReport, compare, diff_bundles
from nodeset_linker.diff.engine import diff_models, node_label
from nodeset_linker.diff.impact import (
    INHERITANCE_DEPTH_LIMIT,
    apply_impact,
    dependents,
    impacted,
    total_impact,
)
from nodeset_linker.diff.model import (
    DEFAULT_IMPACT_LIMIT,
    SCHEMA_VERSION,
    BreakingChange,
    Change,
    MetadataDelta,
    NamespaceChange,
    NodeEntry,
    NodeModification,
    RenumberedNode,
    SemanticDiff,
    json_text,
)
from nodeset_linker.diff.release import (
    Baseline,
    GateOutcome,
    NamespaceVerdict,
    ReleaseVerdict,
    gate,
    load_baseline,
    release_text,
    release_verdict,
)
from nodeset_linker.diff.render import (
    Section,
    console_text,
    html_text,
    markdown_text,
    report_sections,
)
from nodeset_linker.diff.rules import PAPER, RuleContext, RuleVerdict, Severity, verdict
from nodeset_linker.diff.scoping import node_class_filter, scope_model, validate_namespace_filters
from nodeset_linker.diff.waivers import (
    Waiver,
    WaiverFileError,
    WaiverOutcome,
    WaiverSet,
    apply_waivers,
    load_waivers,
)

__all__ = [
    "DEFAULT_IMPACT_LIMIT",
    "INHERITANCE_DEPTH_LIMIT",
    "PAPER",
    "SCHEMA_VERSION",
    "Baseline",
    "BreakingChange",
    "Change",
    "DiffReport",
    "GateOutcome",
    "MetadataDelta",
    "NamespaceChange",
    "NamespaceVerdict",
    "NodeEntry",
    "NodeModification",
    "ReleaseVerdict",
    "RenumberedNode",
    "RuleContext",
    "RuleVerdict",
    "Section",
    "SemanticDiff",
    "Severity",
    "Waiver",
    "WaiverFileError",
    "WaiverOutcome",
    "WaiverSet",
    "apply_impact",
    "apply_waivers",
    "compare",
    "console_text",
    "dependents",
    "diff_bundles",
    "diff_models",
    "gate",
    "html_text",
    "impacted",
    "json_text",
    "load_baseline",
    "load_waivers",
    "markdown_text",
    "node_class_filter",
    "node_label",
    "release_text",
    "release_verdict",
    "report_sections",
    "scope_model",
    "total_impact",
    "validate_namespace_filters",
    "verdict",
]
