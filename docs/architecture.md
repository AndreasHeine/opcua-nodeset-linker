# Architecture — OPC UA NodeSet Linker

The project is a **semantic dependency linker and tree shaker for OPC UA Information
Models**. It is deliberately *not* an XML minifier: `UANodeSet` XML is a serialization
format, never modelling truth. Every decision is made on the semantic model; XML is read
once at the edge of the system and written once at the other edge.

## The one rule that shapes everything

**NamespaceIndex is never used as identity.** Identity everywhere in the codebase is
`(namespaceUri, identifier)` — an `ExpandedNodeId`, with an optional `serverUri` when the
identifier is qualified against another server. A `QualifiedName` carries the URI of the
*namespace of the name*, which may differ from the namespace of the node it belongs to.
Namespace indexes exist only inside a document, they differ between documents, and using them
internally would make merging two NodeSets impossible.

Indexes do appear twice, in ways that are worth knowing about:

* the parser turns a document-local `ns=<index>` id *and* a `BrowseName="<index>:<name>"` into a
  URI *while reading*, against the namespace table of that very document, so identity and export
  use the URI rather than the index. `QualifiedName` retains the source index as a hint as well as
  its resolved URI; an index the document does not declare is a `ParseError`, never a silent
  fallback;
* the same happens for standard `svr=<index>` identifiers: the position in the document's
  `ServerUris` table becomes a server URI (`svr=0` means "the server this document was written
  for" and is stored unqualified); the older linker spelling `srv=` is accepted on input only;
* a root selector `ns=<index>` is resolved against the **merged** namespace table, not
  against one document — see *Dependency Resolution*, "Roots", for the load-order trap this creates.

Consequences:

* merging several files works by URI, not by index;
* a reduced document re-indexes namespaces in sorted URI order, always starting at 1: index 0 is
   the OPC UA namespace for *every* importer, so a custom namespace never takes index 0 even when
   no OPC UA node was retained (see "Export and determinism");
* exporting the same keep set twice produces byte-identical XML (verified: two `link` runs of
  `examples/config.yaml` give the same SHA-256).

## Layer model

Dependencies flow inward for everything except the exporter, which sits **outside** the
semantic layers rather than at the inner XML boundary: `exporter/nodeset.py` imports
`repository.model.SemanticModel` and `validator.semantic.SemanticValidator` and runs the
validator itself inside `export()` when `validate=True` (the default). So the exporter may
import the repository and the validator; the validator does not import the exporter.

The graph engine really has no knowledge of XML, files or indexes — it receives domain
objects and returns domain objects.

```
        cli/          config/          exporter/      (outermost: human interface + output)
          |             |                |   \
          |             |                |    validator/   (exporter validates what it writes)
        pipeline.py ─────────────────────┘
          |
    ┌-----+-----┐
    |           |
  resolver/   retention/          policies/         (decisions: which nodes, why)
    |           |
  graph/     repository/          validator/        (semantic structures + integrity)
    |           |
  models/   parser/                               (domain objects; XML read at the edge)
    |
  utils/                        (text helpers, error types)
```

| Package | Responsibility | Knows about XML? |
| --- | --- | --- |
| `models/` | Fully typed domain objects: `UANode`, subclasses, `ExpandedNodeId`, `QualifiedName`, `FieldMetadata` (the per-field attributes of a datatype definition), `RolePermission`, `NodeClass`, `NodeRole`, `ModellingRule`, `DependencyKind`, `MandatoryLevel`, namespace/model metadata including model-level RolePermissions, AccessRestrictions and the `ServerUris` table of a document, namespace-metadata helpers. | No |
| `utils/` | Glob matching, file reading, the error hierarchy (`LinkerError` base with `ParseError`, `ResolutionError`, `ValidationError`, `ExportError`, `RuleError`). | File IO only |
| `parser/` | Reads `UANodeSet` XML into domain objects; resolves `nsu=`/`ns=`/bare ids and standard `svr=`/`svu=` identifiers to URIs, resolves a qualified `BrowseName` against the document's own namespace table, and reads every `DataTypeField` attribute (`SymbolicName`, `ValueRank`, `ArrayDimensions`, `MaxStringLength`, `AllowSubTypes`, `Value`, `IsOptional`). Undeclared namespace/server indexes are `ParseError`s. The *only* place XML is interpreted. `parse_stream` reads a document incrementally (`utils/xml.iter_root_children`): header tables first, then one node element at a time, converted and released before the next arrives. It keeps root Extensions, Method ArgumentDescriptions, resolved RolePermissions and original Value XML plus a semantic comparison key. | Yes (read) |
| `repository/` | Merged `SemanticModel`: node registry keyed by URI identity, namespace/model metadata, semantic duplicate comparison across typed fields and references, strict reduction conflicts or tolerant diff conflicts with differing field names, source attribution, lookup helpers, unresolved-target detection and reference-type completion. Name-only reference-type resolution refuses ambiguous names rather than selecting one declaration. | No |
| `graph/` | `networkx.MultiDiGraph` over `ExpandedNodeId`, edge metadata `{reference_type, dependency_kind, is_forward, mandatory}`, implicit semantic edges (including node- and model-level RolePermission dependencies), induced subgraphs. | No |
| `resolver/` | Root selectors and directional dependency closure with per-node reasons, CUSTOM-retain seeds, and navigation-only ancestor context. | No |
| `retention/` | Retention engine + policies (STRICT / OPTIONAL_AWARE / RUNTIME / CUSTOM), custom rules, repair of policy-dropped targets. `repair()` returns the brought-back nodes; the pipeline uses that list to re-run navigation repair when the retained set grew. | No |
| `policies/` | Registry mapping a mode name to a policy; documented seam for Conformance Unit / Profile / Facet / Feature Set policies. | No |
| `validator/` | The semantic check suite in `semantic.py` (reference targets, modelling rules, type and subtype hierarchies, datatype definitions and fields, method and variable attributes, encoding references, namespace links and metadata, refinement constraints, required-model cycles) plus external-dependency diagnostics and the opt-in instance-hierarchy checker in `instances.py`, over a (possibly reduced) model. Errors stop a run; warnings do not. | No |
| `lint/` | OPC 11030 best-practice lint over one semantic model (`lint_model`); advisory and information findings only, never a build gate. Used by `validate --best-practices` / `--fail-on-best-practices`. | No |
| `exporter/` | Writes the retained subset as a self-contained `UANodeSet`; assigns namespace indexes and the `ServerUris` table here and nowhere else, re-indexes qualified names and RolePermission IDs, preserves root Extensions in merged output, refuses split export when global root Extensions cannot be safely distributed, writes the `DataTypeField` attributes it kept, and runs the validator again when `export(validate=True)` is called directly. | Yes (write) |
| `reports/` | Statistics, dependency report, namespace report, validation text. | No |
| `explain/` | Answers "why is this node retained" with the concrete dependency path. | No |
| `diff/` | Compares two `SemanticModel`s by URI identity — namespace, identifier and server qualification: `identity.py` owns stable identity text and `index.py` builds the identity-keyed lookup and hierarchy indexes; the engine compares added/removed/modified/renumbered nodes, references, definitions and modelling rules, then reports namespace totals, rule verdicts, impact, and console/markdown/HTML/JSON rendering. XML is never compared. | No |
| `config/` | Pydantic-validated YAML configuration; custom rule translation. | File IO only |
| `cli/` | Click commands `analyze`, `link`, `explain`, `stats`, `validate`, `diff`, `init` and `examples`; rich rendering. `stats`, `validate` and `diff` read a NodeSet file or split-export bundle; `diff` scopes a report with `--namespace`, `--exclude-namespace` and `--node-class`. | No |
| `ports.py` | Library seams (`ModelSource`, `NodeSetSource`, `BundleSource`, `InMemorySource`): how a semantic model is obtained without the pipeline or diff API touching files or Click. | No |
| `pipeline.py` | The single ordered composition of all layers. | No |

### Split export

The export strategy is selected only after the existing reduction and semantic validation.
`exporter/split.py` validates the complete shipped subset and partitions its declarations by
NodeId namespace URI. Each `NodeSetExporter` retains bundle-wide identifier resolution but
serializes declarations only for its `document_namespace`. Sibling outputs are not added to
the global external-model set: their nodes must exist in the validated retained graph.

Namespace/server indexes and aliases are local to each document. Its model header declares
the owned model and relevant required models, not every referenced namespace as a shipped
model. Subset-marker rewrites are calculated against the entire retained graph, so splitting
does not itself make an unreduced namespace a subset.

`SemanticModel.namespace_dependencies()` provides the URI-keyed direct-use relation shared
by the manifest and namespace report. It includes serialized identifiers and qualified
BrowseNames, including external uses; it is neither transitive closure nor a load-order DAG.
The legacy reference-target-only report field remains unchanged.

Split publication stages files and the manifest in a temporary sibling directory, then
renames the bundle into an absent or empty destination. Non-empty destinations are refused.
The manifest contains namespace URIs, deterministic safe filenames, dependency edges and
the configured external set. `LinkResult.output_path` is the output directory in split mode;
`output_files` maps owned URIs to written paths and `manifest_path` points to the manifest.
Analyze-only runs report planned relative filenames without populating written-output paths.

In a normal CLI run validation happens twice: `pipeline.run()` validates the retained set
and raises `ValidationError` before the exporter is reached, and `export()` validates the
same subset again when `validate=True`. Turning `validate_before_export` off skips the
exporter's semantic check, but the document is still built once up front and refused if any
identifier cannot be written or any class-illegal source attribute would be omitted — skipping
validation never becomes silent pruning or data loss. The pipeline's check is unconditional.

## Domain model

Nodes are frozen `@dataclass(slots=True)` objects with read-only `attributes` mappings. `UANode.__post_init__`
copies each caller-provided mapping into a `MappingProxyType`, so neither mutation through the
node nor later mutation of the caller's original dict changes the node. Nodes remain **not
hashable** because their mapping is unhashable; nothing needs hashed nodes: every registry, graph
vertex and keep set is keyed by the `ExpandedNodeId` identity, which is hashable. The parser also
retains the original serialized `Value` for export and a derived semantic key that resolves
NodeId and QualifiedName document-local indexes for duplicate comparison.

Custom constructors use two-argument `super(Class, self)` because zero-argument `super()`
is incompatible with slotted dataclasses on Python 3.12.

* `UANode` — base for objects; subclasses `UAObject`, `UAVariable`, `UAMethod`, `UAObjectType`,
  `UAVariableType`, `UADataType`, `UAReferenceType`, `UAView`, `UAInterface` add the attributes
  their node class actually needs (`DataType`/`ValueRank`/`ArrayDimensions` for variables and
  variable types, `Definition`/`is_encoding` for datatypes). Class fields the class does not use
  stay at their defaults rather than being removed: the shared base keeps `value_xml`,
  `extensions_xml`, typed `role_permissions`, `argument_descriptions_xml`, `parent_node_id` and
  `method_declaration_id` for every node, which keeps diff and export able to read one shape.
* `NodeRole` classifies *semantic meaning*: base type, abstract type, structure, enum, union,
  option set, encoding, interface, type definition, placeholder, argument, instance, method,
  view, and `NAMESPACE_METADATA`. The parser derives `NAMESPACE_METADATA` from a
  `HasTypeDefinition` pointing at `NamespaceMetadataType` (i=11616), a `SymbolicName` ending in
  `NamespaceMetadata`, or a `UA_NamespaceMetadata*` browse name
  (`parser/nodeset.py`, `_derive_role`); the subset-marker logic and the `NAMESPACE_METADATA_MISSING`
  warning depend on it.
  `is_hard_dependency` lists the roles that may never be dropped (abstract type, base type,
  structure, enum, union, option set, encoding, interface, type definition, placeholder).
  `is_droppable` exists (`models/node_class.py`, `NodeRole.is_droppable`) but no code calls it —
  across `src/` and `tests/` its only occurrence is its own definition. Retention decides with
  `is_hard_dependency` plus the modelling rule instead (`retention/engine.py`, `RetentionEngine.decide`).
* `ModellingRule` covers Mandatory (i=78), Optional (i=80), MandatoryPlaceholder (i=11510),
  OptionalPlaceholder (i=11508), `ExposesItsArray` (i=83) and `NO_RULE`; the export always writes
  the standard identifiers. The pre-schema ids 290/387 and the older linker placeholder ids 462/463
  are still *read* as the same rules, but never written. In XML a rule is a reference, not an
  attribute:
  `<Reference ReferenceType="HasModellingRule">i=80</Reference>`. Absence of a rule is **not**
  optionality: OPC UA instance declarations without a rule are mandatory, so
  `mandatory_level_of()` returns `MANDATORY` unless the document explicitly says Optional.
* `Definition` models Structure fields, Enum values, Union alternatives and OptionSet values,
  each with a `FieldMetadata` holding supported attributes (`SymbolicName`, `ValueRank`,
  `ArrayDimensions`, `MaxStringLength`, `AllowSubTypes`) plus `DisplayName`, `Description`,
  `Value` and `IsOptional`. Schema defaults are normalized to their semantic values and omitted
  from output; an explicitly stated default is therefore not preserved as literal XML attribute
  presence. These are domain objects, not XML children.

## Graph engine

Vertices are keyed by `ExpandedNodeId`; the payload lives in a separate `_NodeData` dict so
networkx attribute dicts hold only edge metadata. A `MultiDiGraph` is required because the
same node pair can be connected by several references (`HasComponent` plus a custom
reference, or forward and inverted directions).

Two kinds of edges are created:

1. **Declared references** — every `<Reference>` element, classified through
   `STANDARD_REFERENCE_TYPES` (`HasSubtype` → INHERITANCE, `HasEncoding` → ENCODING,
   `HasInterface` → INTERFACE, `HasDescription` → OPTIONAL, `Organizes` → NAMESPACE, …); a
   reference whose name is not in that table becomes STRUCTURAL. An edge always goes from the
   node that declares the reference to its target, whatever `IsForward` says: official
   documents name their base with `IsForward="false"`, which reads as "I need that node", and
   a forward HasSubtype instead declares a subtype at its base.
   A datatype's `HasSubtype` edge is classified **DATATYPE** rather than INHERITANCE
   for reporting, but traversal follows reference semantics and direction, not just category.
   All subtype dependencies point toward bases; types and datatypes do not pull unrelated users.
   Inverse ownership declarations discover children. Parents/folders can be retained as
   navigation-only context without expanding siblings.
2. **Implicit semantic edges** — dependencies the XML does not express as references: a
   variable's DataType, structure fields, union alternatives, MethodDeclarationId, ParentNodeId,
   and encoding/argument datatype identifiers in Value. Values' dependency identifiers are
   resolved at parse time and remapped at export time.

## Export and determinism

`NamespaceIndexAssigner` collects every URI the written document has to speak about: the
namespaces of the retained NodeIds, the namespaces of their reference targets, **and** the
namespaces of qualified browse names. Index 0 is always the OPC UA namespace — an identifier
without an `ns=` prefix means namespace 0 to every importer, so handing index 0 to a custom
namespace would silently re-point its ids there. Even a subset that retains no OPC UA node
numbers its namespaces from 1, and the OPC UA URI is absent from `NamespaceUris` only because
nothing in the document refers to it. Servers are collected the same way: every identifier that
carries a server URI (node id, reference target or reference type) goes into a `ServerUris` table
in URI order, and `svr=<index>` is written from that table (`exporter/nodeset.py`,
`NodeSetExporter._server_table`).

Nodes are emitted sorted by assigned id, references and definitions in declaration order, and
no `LastModified` is written: the same keep set yields byte-identical XML.

The writer produces the schema form of OPC 10000-6 and nothing else — `NamespaceUris` and
`ServerUris` with plain `<Uri>` entries (indexes are the table positions, index 0 never listed),
`Models` with `ModelUri`, `XmlSchemaUri`, `Version` (display string, OPC 10000-6 Annex F.2),
`PublicationDate`, `ModelVersion` (a `SemanticVersionString` per §12.41), `Aliases`
for the UA reference types referenced by name, ids of namespace 0 written bare, browse names
qualified with the index of *the namespace the name belongs to* (`exporter/nodeset.py`,
`NodeSetExporter._browse_name`),
and interfaces as `UAObjectType` (the schema has no `UAInterface` element). Three details are worth
stating exactly:

Every built document is validated against the bundled OPC Foundation `UANodeSet.xsd` before it
can be written. The same check applies to each file in a split export; semantic validation remains
a separate additional check.

* a **`Model` entry** is written only for a namespace the retained nodes actually use: a
  namespace that contributed no node contributes no `Model` entry, and an externalized model
  contributes none either (`exporter/nodeset.py`, `NodeSetExporter.build_document`). Its
  **`RequiredModel` children are filtered the same way** — a requirement pointing at a namespace
  that is not in the document's `NamespaceUris` is *omitted*, not written, because a dependency
  nothing in the file resolves would claim a model the export does not ship and does not externalize
  (`exporter/nodeset.py`, `build_document`; asserted by
  `tests/test_precise_reduction.py::test_unused_required_model_is_not_misrepresentation_as_external`).
  For a single-namespace export (`exporter/split.py`) the dependency edges the reduction actually
  created are added to the declared requirements, so the header states what that file really uses.
  The linker never invents a `RequiredModel` when the source metadata lacks it.
* an **externalized model** (`external:`) contributes no nodes and no `Model` entry of its own; its
  URI is written to `NamespaceUris` only because something references it, and its dependency is
  preserved as a `<RequiredModel>` child only when existing model metadata declares that
  requirement, with the version metadata the source declared
  (`exporter/nodeset.py`, `build_document` and `_required_attrs`). An identifier pointing at it is
  written through the index that
  namespace got — everywhere an identifier appears, not only in `<Reference>`: `DataType`,
  `ParentNodeId`, `MethodDeclarationId`, the `ReferenceType` attribute, and the `DataType` of
  structure fields and union alternatives (`exporter/nodeset.py`, `_id_of` and `_serialise`).
  Silently dropping such an
  identifier would leave the file relying on a model it never mentions. Namespace 0 keeps index 0,
  so externalizing the OPC UA namespace writes no `<Uri>` entry and bare ids (`i=11715`).
* `IsAbstract` is written **only when it is `true`** (`exporter/nodeset.py`, `NodeSetExporter._serialise`).
  The parser normalizes an explicit `IsAbstract="false"` and an absent attribute to the same
  value, so a declared `false` cannot be re-echoed; the schema default is `false` either way. An
  interface that did not say so is exported as `<UAObjectType … BrowseName="1:ILegacy">` with
  no `IsAbstract` attribute — as `tests/data/legacy_namespace.xml` does.

Older spellings are read but never written, so an importer that validates against
`UANodeSet.xsd` accepts the file. What the reader still accepts silently: rule ids 290/387 and
a `<ModellingRule Id="…">` element, attribute-form references (`ReferenceType`/`TypeId`/
`TargetId`), `UriIndex`/`Alias` on `<Uri>` entries, a `<NamespaceMetadata>` header element,
`DefinitionType`/`EnumeratedValues` in definitions, a `<UAInterface>` element, and the legacy
`srv=` server prefix — it is normalized to the standard `svr=`/`svu=` form on output. A `ns=`
or `svr=` index the document does not declare is *not* accepted silently: it
raises `ParseError`. A `DataType` spelling that neither the document's `Aliases` table nor a
standard OPC UA name resolves raises `ParseError` too — guessing a datatype would silently
retype a variable or a structure field. Only a field that declares *no* `DataType` takes the
schema default, `BaseDataType`.

Reduced namespaces are marked by rewriting the `IsNamespaceSubset` property of their
`NamespaceMetadataType` object (OPC 10000-5) to `true`; for a namespace not reduced by this run,
the source property value is left unchanged. If the metadata object or its property was not
retained nothing is invented — the
validator warns and the namespace report says the marker is missing. **A reduced namespace is
exactly what gets exported**; nothing blocks on incompleteness as such. What blocks is a
validation **error**: `pipeline.run()` raises `ValidationError` before the exporter runs
(`pipeline.py`, `LinkerPipeline.run`), and `ExportError` comes only from `exporter/nodeset.py`
when `export(validate=True)` is called directly (`exporter/nodeset.py`, `export`). A namespace whose
metadata object was dropped is a warning and exports fine — `out/reduced.xml` marks both
namespaces `IsNamespaceSubset=true` and validates with no findings.

## Deployment

The CLI is the only layer that renders or touches a terminal, so the same pipeline runs as a
one-shot job: `Dockerfile` builds the library plus the console script from `pyproject.toml` with
the runtime dependencies only, runs as a non-root user with `/work` as the mounted input directory,
and uses `ENTRYPOINT ["nodeset-linker"]` so the container's arguments are the CLI's own
(`docs/usage-guide.md#running-as-a-one-shot-container-job`). The job contract is the exit code plus
the artifact on stdout (`--json`, `--markdown`, `--html`); a failure in `--json` mode is one JSON
record on stderr naming the kind and the gate, which is what a CI wrapper reads.

Memory is bounded by the XML layer, not by the pipeline: `utils/xml.py` refuses a document above
`MAX_XML_BYTES` (64 MiB) before parsing, and `iter_root_children` enforces the same cap chunk by
chunk while streaming. A DOM parse holds the document and the objects it converts; a streamed parse
(`--stream`, `parse_nodeset(path, stream=True)`) releases each node element as it is converted, so
peak memory tracks the declared nodes. Consumers size containers from the input pair, not from a
fixed process footprint.

## Extensibility seam

Because retention consumes `NodeRole`, `ModellingRule` and `DependencyKind` — never XML — new
policy kinds plug into `policies/registry.py` without touching parser, graph or exporter:
Conformance Unit policies, Profile policies, Facet policies, Feature Set policies. The graph
engine stays untouched for all of them.
