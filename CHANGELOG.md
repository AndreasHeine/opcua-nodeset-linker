# Changelog

Notes per released version, newest first. Releases up to `0.6.0-alpha` were pre-release
(`-alpha`); `1.0.0-beta` is the release-candidate line, so a behaviour change in the verdicts of a
finding can still land in a beta, but rule ids, JSON keys and library signatures do not move
(README "Release policy").

Rule ids are `BP-*` slugs that never encode a clause number of one paper revision; the cited
`§` numbers refer to OPC 11030 *Best Practices for Companion Models* v1.03.03, whose source
text ships in `docs/spec/OPC-11030-v1.03.03.md`.

## Unreleased

Merged work since `1.0.0-beta.1`, collected here until the next release. The batch is the
Phase 0–3 conformance program: the validator grew from its core semantic checks into a
normative semantic validator — statically decidable rules of OPC 10000-3/-5/-6 with a
frozen-edition model and honest `INDETERMINATE` states — and diff reports now say whether
their inputs were validated. The diagnostic inventory stands at 236 finding codes, each
traced to a clause and a pinning test by `docs/requirement-matrix.md`.

### Added

- **Normative semantic validator** — `validate` now enforces the statically decidable rules
  of OPC 10000-3/-5/-6 against the frozen editions (Part 3/5/6 1.05.06–1.05.07), not just the
  core checks. New rule families:
  - **Reference-class constraint matrix** (Part 3 §7) — source/target NodeClass rules keyed on
    the resolved namespace-zero identifier, so a vendor ReferenceType that merely shares a
    standard name stays unpoliced: Organizes, HasModellingRule, HasTypeDefinition, HasEncoding,
    GeneratesEvent/AlwaysGeneratesEvent, HasNotifier, HasInterface (BaseInterfaceType lineage),
    HasAddIn, IsDeprecated and AssociatedWith, plus the hierarchical self-reference ban (§7.3)
    and the Property-as-source ban over every HierarchicalReferences subtype (§5.6.2/§7.3).
  - **Event-source contract** (§7.17/§7.18) — HasEventSource/HasNotifier source classes, the
    SubscribeToEvents bit for Object/View sources, the ObjectType/InstanceDeclaration exception,
    and a ban on event-source cycles over vendor ReferenceTypes whose HasSubtype closure reaches
    i=36.
  - **Constraint inheritance** (§5.3.3.3(3)) — a vendor subtype of a policed standard ReferenceType
    inherits the standard rule through its nearest namespace-zero ancestor; a lineage that cannot
    finish is reported `SUBTYPE_CONSTRAINT_INDETERMINATE` instead of passing silently.
  - **DataTypeRefinement / SubtypeRestriction family** (§7.22–§7.30) — source/target class and
    cardinality rules, BrowseName duplication, and a value/structure bridge that matches
    refinement fields against the *inherited* structure field set: the identical-DataType rule
    (§7.24/§7.28), field matching (§7.25), optionality (§7.26/§7.27), the bound-DataType subtype
    rule (§7.29) and the §7.22 exposure schema.
  - **DataTypeDefinition flags** (Part 6 F.12–F.14) — `IsUnion` and the per-field `IsOptional` /
    `AllowSubTypes` flags must map to one of the five mapped definition kinds, and an OptionSet
    subtype must repeat or refine every bit of the supertype's OptionSetValues (§8.40).
  - **Edition model** — strict / compatibility / legacy profiles. `MODEL_VERSION_SYNTAX` is
    profile-aware (an older `ModelVersion` form is an error only under the pinned target
    profile), and `MODEL_VERSION_BEYOND_FROZEN_TARGET` reports a stated version newer than the
    frozen core (1.5.7 / OPC 10000-6 1.05.07) as indeterminate under `--strict`.
- **`INDETERMINATE` is a first-class validation state** — validation ends in PASS / FAIL /
  WARNING / INDETERMINATE, and every unsupported or statically undecidable Value/argument shape
  is pinned to a named indeterminate code (e.g. `VALUE_OPTIONSET_SEMANTICS_INDETERMINATE`,
  `METHOD_ARGUMENT_DATATYPE_INDETERMINATE`) instead of passing silently; `--strict` gates
  indeterminate checks as failures.
- **Requirement matrix with a freshness gate** — `docs/requirement-matrix.md` traces every
  finding code to its clause, scope/default/non-applicability rationale and pinning tests;
  `tests/test_requirement_matrix.py` AST-extracts the codes from the validator and fails the
  suite when a code has no matrix row, so the inventory cannot silently drift.

### Fixed

- **Unvalidated diffs no longer pass as identically clean without a marker** — `diff --validate`
  validates each input semantically before comparison, and the report now records that fact: the
  JSON payload gains an additive `"validated"` key and all four renderers mark a report whose
  inputs were *not* validated, so a malformed model can no longer diff as "No semantic
  differences found" with no indication. A blocking strict default was rejected on corpus
  evidence — all 11 standalone example files honestly fail single-file semantic validation — so
  the honest closure is the marker and `--validate` stays opt-in. The committed demo3/demo4
  artifacts were regenerated (purely additive).

### Changed

- **`validate` reports more** — the expanded validator emits many more findings than
  `1.0.0-beta.1`'s core checks. On the beta line a verdict's behaviour may still move, but
  finding codes, report buckets and the requirement matrix keep the inventory stable and
  traceable.
- Documentation synchronized with the implementation across README and `docs/` (verified numbers
  and transcripts, rule ids, the exit-code contract, the XSD hash, the paper path); the
  exporter's `omitted` docstring now matches the code, which refuses a write on class-illegal
  attributes.

### Scope

The validator judges static semantic structure against the frozen OPC UA editions; it does not
certify OPC UA runtime or server conformance, and it is not Companion Specification certification.
The Phase-4 independent domain review remains a documented gate, and the open gaps in
[docs/semantic-diff.md](docs/semantic-diff.md) §5 stay open. As on the beta line, finding codes,
JSON keys and library signatures stay frozen while a verdict's behaviour may still move;
`--exit-codes-v2` remains opt-in and becomes the default at `1.0.0`.

## 1.0.0-beta.1 — 2026-12-18

The beta line's second release turns the diff from documents the tool itself produces toward
the official models real servers publish — and adds the first opt-in check against *declared
instance types*.

### Added

- **Opt-in instance hierarchy validation** — `validate --instance-conformance --instance ID`
  checks selected Objects and Variables against loaded type declarations. Repeatable `--context`
  inputs supply companion models, `--include-nested-instances` checks reachable instances against
  their own types, and `--assume-complete` makes missing required children definite violations.
  Unknown bases, reference types and unsupported rules remain indeterminate instead of becoming
  guessed conformance results. A partial hierarchy check, not server or Companion Specification
  certification.
- **Official companion-model showcase** — `examples/demo5` reduces the official Machinery companion
  model from the pinned `UA-Nodeset` submodule; `examples/companion-showcase` combines a real machine
  instance with official companion NodeSets and demonstrates a server/client read over `asyncua`.
  A dedicated CI job (`companion-models`) validates, reduces and reloads the official models against
  the pinned revision; `nodeset-linker examples` lists both; `scripts/check_official_nodesets.py
  --submodule` runs the manual check against local files instead of downloading.

### Fixed

- **Inverse reference declarations are not removals** — when a reference is spelled on one endpoint
  in the old document and on the *opposite* endpoint in the new one, the diff no longer reports a
  removal plus an addition of the same logical edge (`HasInterface` is indexed by implementer
  regardless of direction). Explicit duplicates still count: two declarations reduced to one remain
  a finding.
- **Standard placeholder modelling-rule IDs** — parsing and export use the OPC UA Core IDs
  `i=11508` (`OptionalPlaceholder`) and `i=11510` (`MandatoryPlaceholder`); the linker-specific
  `i=463`/`i=462` spellings remain accepted only as legacy input. Vendor namespaces cannot be
  confused with standard rules by numeric look-alikes.
- **OptionalPlaceholder retention** — optional placeholders may still be omitted; mandatory
  placeholders remain hard declarations.
- **Percent signs survive `ExpandedNodeId` round-trips** — `%` is the escape character of the
  `nsu=`/`svu=` encoding and is now written `%25`; a literal percent in a namespace or server URI
  used to come back decoded as a different character (hypothesis found `%00` read back as
  `\x00`), silently corrupting the node's identity.

### Changed

- **Documented diff limitations** — `docs/semantic-diff.md` closes the reference-multiplicity gap
  and states two open ones: re-spelled identifiers inside raw `<Value>` text can raise false
  advisories (gap 9), and document-local namespace indexes in spelled argument lists /
  `MethodDeclarationId` can produce false `BP-MethodSignature-Immutable` findings on
  merged-vs-split exports (gap 10) — such a diff is not an equivalence gate.
- Repository hygiene: `UA-Nodeset` ships as a pinned submodule; docs cleaned up (OPC 11030 paper
  moved to `docs/spec/`, UI mockups removed).

### Scope of this release

Verdict *behaviour* may still move on the beta line — the inverse-reference fix is exactly that;
rule ids, JSON keys and library signatures stay frozen per the release policy. `--exit-codes-v2`
remains opt-in and becomes the default at `1.0.0`. The open gaps in `docs/semantic-diff.md` §5
stay open.

## 1.0.0-beta — 2026-12-15

The first release that states what it guarantees. Everything the tool reports to a consumer —
`BP-*` rule ids, the JSON payload, the exit codes, the library signatures — is now covered by a
written policy (README "Release policy") and a documented threat model (`SECURITY.md`), and the
claims in those documents are asserted by tests rather than kept in prose.

### Added

- **Machine-readable failure records** — with `diff --json`, a failure writes one JSON object to
  stderr (`kind`, `message`, `exit_code`, plus `rule_id`, `severity` and `gate` when they apply)
  instead of prose; stdout stays the report payload. Failure kinds are `usage`, `parse`,
  `validation`, `export`, `waiver` and `gate`.
- **Benchmark budget** — `scripts/benchmark_diff.py` gains `--budget SECONDS` (exit 1 when the
  pipeline exceeds it) and `--json`; CI runs it on the committed `examples/demo3` fixture pair on
  the Linux leg and uploads the timings as the `diff-benchmark` artifact. It stays out of the unit
  suite.
- **`--verbose`** — prints the library's stdlib `logging` records (dropped references, omitted
  class-illegal attributes, tolerated merge conflicts, scoping) on stderr.
- **`nodeset_linker.utils.logging`** — the package logger with a `NullHandler` (silent by default),
  `configure()` / `reset_logging()`, and `FailureRecord` for consumers that call the library
  in-process.
- **Incremental parsing** — `--stream` on `diff`, `validate` and `stats` (and `stream=True` on
  `parse_nodeset`, `load_nodesets`, `NodeSetSource` and `BundleSource`) reads a document node by
  node through `nodeset_linker.utils.xml.iter_root_children`: each node element is converted and
  released before the next arrives, so peak memory tracks the nodes instead of a DOM tree. The
  hardened parser options and the byte cap are the same ones the document-wide path uses; the cap
  is enforced while reading.
- **Property-based invariants** — `tests/test_property_invariants.py` (hypothesis) generates NodeSets and
  asserts the identity claim the diff layer rests on: a namespace re-index, a shuffled node order and an
  exported copy all diff as identical, a closure export ships exactly the closure and stays
  self-contained, and re-exporting a reduced document changes nothing it kept. The sample count drops
  when `CI` is set so the OS/Python matrix stays fast.
- **Hostile XML corpus** — `tests/test_hostile_xml.py` asserts entity bombs stay unresolved, XXE and
  external DTD declarations never read a file or reach the network, oversized documents are refused
  before parsing and while streaming (including a document larger than it claimed), libxml2's nesting
  depth limit is reported as a `ParseError`, and malformed, wrong-root, empty and missing inputs fail
  through every entry point — `parse_xml`, `parse_fragment`, `iter_root_children`, `parse_nodeset`,
  `load_nodesets` and the CLI, with and without `--stream`.
- **Container image** — `Dockerfile` builds the library plus the CLI with the runtime dependencies
  only (no dev extras, test data or examples) and runs as a non-root user with `/work` mounted;
  `ENTRYPOINT ["nodeset-linker"]` makes the image a one-shot job whose arguments are the CLI's own.
  CI builds the image and runs `--version` plus a streamed `--json` diff inside it. `.dockerignore`
  keeps the suite and demo artifacts out of the build context.
- **Release policy** — README "Release policy" states what is guaranteed stable (`BP-*` rule ids,
  severity as the only movable part, exit codes, additive JSON keys, library signatures) and how a
  deprecation is carried out; `SECURITY.md` holds the support matrix, the threat model (a hostile
  NodeSet, a CI pipeline that trusts the exit code) and how to report a vulnerability.
  `--exit-codes-v2` becomes the default at 1.0, with `--exit-codes-v1` kept for the 1.x line.

### Changed

- Exit codes stay stable (any failure is 1); `--exit-codes-v2` distinguishes 2 usage, 3 breaking,
  4 advisory and 5 release verdict, and the gate's stderr line now states the code it returns.
- Rich is a CLI-only dependency: `nodeset_linker.diff.render` emits plain text, Markdown and HTML,
  and the coloured console markup moved to `nodeset_linker.cli.render` (`console_markup` is no
  longer exported from `nodeset_linker.diff`; `report_sections()` is).
- `nodeset_linker.__version__` re-spells the version distribution metadata carries (`1.0.0b0`) into
  the words the release is announced in (`1.0.0-beta`), so `nodeset-linker --version`, the tag and
  the changelog say the same thing.

### Fixed

- **The image's console script is on PATH** — the image installed with a prefixed tree instead of a
  rooted one, which landed `nodeset-linker` in `/usr/local/usr/local/bin` and made
  `docker run nodeset-linker` fail with `exec: "nodeset-linker": executable file not found`.

### Removed

- **Documentation-text tests** — the suite no longer asserts the wording of `README.md`,
  `CHANGELOG.md`, `SECURITY.md`, `docs/usage-guide.md`, `docs/architecture.md` or a CI workflow file.
  Those tests re-checked prose and cost CI time without protecting behaviour; the code-level guards
  stay (the hardened parser, the hostile-XML corpus, the export refusal, the release gate, the
  rule-id registry, the source scan for XML parse entry points). `tests/test_release_policy.py` is
  gone, and the docs assertions in `tests/test_deployment.py`, `tests/test_observability.py` and
  `tests/test_benchmark.py` were dropped with it.

### Scope of this release

The beta freezes the contract, not the coverage: the diff still judges semantic structure and
best-practice rules, not OPC UA runtime conformance, and the open gaps in
[docs/semantic-diff.md](docs/semantic-diff.md) §5 stay open. `--exit-codes-v2` stays opt-in through
the beta and becomes the default at `1.0.0`, where `--exit-codes-v1` remains available for the 1.x
line.

## 0.5.0-alpha — 2026-11-26

This release makes NodeSet exports safer to reduce and more faithful to their source documents.

### Added

- **Schema-validated exports** — every serialized NodeSet, including split exports and exports
  with semantic validation disabled, is checked against the bundled OPC UA NodeSet XSD v1.05.04.
  The schema is included in built wheels.
- **Variant index re-mapping** — NodeIds, ExpandedNodeIds and QualifiedNames inside `Value`
  elements are resolved through their source namespace/server tables and re-indexed for output.
  Export refuses unresolved indexes rather than copying potentially stale values.
- **Localized metadata preservation** — locale-bearing display names, descriptions, inverse names
  and datatype-field metadata, as well as value translations, survive parsing and export.

### Changed

- **ExpandedNodeId serialization follows the standard** — output uses `svr=` and `svu=` forms
  with encoded URI components; the parser continues to accept legacy `srv=` input.

### Fixed

- **Export no longer silently loses definition data** — if a datatype field or union alternative
  cannot be represented in the output, normal and split exports refuse instead of pruning it.

### Scope of this release

Exports are checked against the bundled NodeSet XSD and the implementation is tested against
official NodeSets. This does not certify every OPC UA semantic or runtime conformance requirement.

## 0.4.0-alpha — 2026-11-10

An audit pass over the input paths and the export: every XML read hardened, every refusal stated
instead of quietly pruned, and the strictness a consumer has to account for.

### Added

- **One hardened XML parser** (`utils/xml.py`) — `parse_xml` and `parse_fragment` read through a
  `SECURE_PARSER` that never resolves entity or DTD declarations (no expansion bomb), caps a
  document at 64 MiB and keeps network access off while parsing. Every reader in the package and in
  `scripts/` goes through it — the NodeSet parser, the CLI schema check, the exporter's embedded
  fragments, the official-nodeset script — so the hardening cannot be bypassed.
- **Exporter accounting per build** — `dropped` lists every identifier `build_document()` omits and
  `omitted` lists the class-illegal attributes it gates (a `Value` on a non-variable, an
  `InverseName` on a non-reference-type). Both reset at the start of every build, so they describe
  the document just built instead of accumulating across rebuilds.
- **`write()` takes an optional pre-built document** — `export()` reuses the document it probed
  instead of serialising a second time, so the hook a subclass overrides still runs.
- **Base-declared subtype links** (OPC 10000-6) — a base that declares `HasSubtype` from its own
  side (`IsForward="true"`) counts as a base. Graph and validator share one
  `forward_subtype_declarations` builder, so both classify the same hierarchy.
- **Identifier-keyed dependency report** — entries are keyed by `ExpandedNodeId.as_xml()` and the
  human name moved into a `labels` map: the same BrowseName in a vendor namespace and in the UA one
  is two entries, not one merged one, and the console renders the labels. A node typed by id
  `11616` counts as namespace metadata only when that type definition lives in the OPC UA namespace.
- **Supply-chain pins** — every `uses:` ref in `ci.yml` and `publish.yml` is pinned to a commit SHA
  with its version in a trailing comment, and `.github/dependabot.yaml` opens weekly PRs for the
  actions and for pip.
- **Hot paths that stopped rescanning** — duplicate member grouping counts once instead of a
  per-name `count()` scan, method argument lookup builds one index per side (`ModelIndex.arguments`)
  instead of walking the whole model per method, and namespace subset marking groups node counts and
  metadata objects in a single pass.
- **Official nodesets checked end to end** — `scripts/check_official_nodesets.py` validates the
  `--ref` shape before downloading, writes each download atomically through a `.part` file with a
  30 s timeout, and XSD- and semantically validates the *written* file as well as the sources.
- **Tests** — the suite grew to 708 (34 added): export refusals and gated attributes, a subtype
  chain deeper than the recursion limit, base-declared subtype links, identifier-keyed reports,
  strict config keys and selectors, hardened parsing and bundle paths, and the version a release
  states in two places.

### Changed

- **Config keys are checked** — `extra="forbid"` on `LinkerConfig` and `CustomRulesConfig`: a
  typo'd key (`ouput:`) fails the load instead of running with defaults. Custom-rule errors name the
  YAML spellings a user types (`namespace`, `browseName`, `nodeClass`, `modellingRule`), not the
  dataclass fields they fill.
- **`namespaceUri=` selectors are identity** — the full URI, a trailing slash tolerated on either
  side, instead of a suffix match. A partial selector that used to match now reports that it matched
  nothing, and a vendor namespace that merely *ends* with the wanted URI is no longer selected.
- **`modellingRule=` takes exact spellings** derived from the `ModellingRule` enum (`Optional`,
  `Mandatory`, `OptionalPlaceholder`, `MandatoryPlaceholder`, `None`), case-insensitive; globs are
  rejected there, and `None` selects rule-less nodes.
- **An export that cannot write an identifier refuses** — `export()` builds the document once and
  refuses the write when anything was dropped, so `validate_before_export: false` can no longer turn
  into silent data loss. Gated illegal attributes are recorded in `omitted`; the safe export still
  refuses only on identifiers that cannot be written.
- **Dependency-report JSON keys are identifiers** — `roots`, `dependency_origins`,
  `retention_reasons`, `mandatory_nodes` and `optional_nodes` carry `as_xml()` identifiers, and the
  human names come from the new `labels` map. A consumer that keyed entries by BrowseName has to
  read `labels`.
- **`prune_navigation` is now `repair_navigation`** — it rewrites the references of the nodes that
  are retained, it does not prune them.
- **A split document states only the model its source declared**, and the companion-file naming
  check compares spellings case-insensitively (the official DI file is `Opc.Ua.Di.NodeSet2.xml`
  although its alias is `DI`).
- **Bad inputs are reported, not raised** — `stats` and `validate` name the file that failed
  instead of printing a traceback, and a corrupt schema is a failure rather than a crash.
- **Hierarchy verdicts can move for documents that declare subtypes from the base side** — those
  links count as bases now, so the subtype hierarchy and its cycle check see edges the previous
  first-base-only walk missed.

### Fixed

- A subtype chain deeper than the recursion limit no longer raises `RecursionError`: the multi-base
  `HasSubtype` walk keeps an explicit enter/exit stack, and it walks every declared base rather than
  only the first, with a shared visited set so inheritance diamonds stay linear.
- A `QualifiedName` is qualified by the namespace URI, never by a document-local index.
- `nodeset_linker.__version__` still said `0.2.0-alpha` while the project shipped `0.3.0-alpha`; it
  now matches the project version, and a test pins the two together so a release cannot forget one.

### Scope of this release

The same boundary as 0.3.0-alpha: the tool judges semantic structure and best-practice rules. It
does not certify OPC UA conformance, and it does not verify runtime value/datatype compatibility or
server behaviour.

## 0.3.0-alpha — 2026-11-08

The semantic diff stopped being a report of differences and became a release gate: every
finding carries the best-practices rule behind it, and the tool answers whether a published
namespace may be reused.

### Added

- **Rule engine** (`diff/rules.py`) — one registry maps every change kind to a verdict with a
  severity bucket (BREAKING / ADVISORY / INFO), a stable rule id, a rationale that says why a
  consumer breaks, and the clause as provenance. 111 rule ids; `--json` reports each under
  `severity`, `rule_id`, `rationale` and `clause`, and the payload names the paper it judges.
- **Severities aligned to §3.2 and §3.2.17** — added structure fields, enum values, union
  alternatives and OptionSet bits are BREAKING (§3.2.4–§3.2.8); removing an optional
  InstanceDeclaration or detaching an Optional component is BREAKING (§3.2.16); a moved
  identifier is BREAKING (`BP-NodeId-Immutable`, §3.2.17/§11.3); `SymbolicName`, `InverseName`
  and field/alternative order dropped to ADVISORY (§2.1.2, §2.2, §3.2.17).
- **Method signatures** compared against both models (`BP-MethodSignature-Immutable`, §3.2.11),
  including the argument list spelled in an older-style property value; an argument variable's
  datatype change is stated once on the method, with argument metadata as information
  (`BP-MethodArg-Metadata`).
- **Hierarchy rules by where a type sits** — insertion inside a branching tree or the event
  hierarchy is BREAKING (§3.2.9, §3.2.15), a bottom addition advises, an inconsistent supertype
  or an enum under a non-enum base is BREAKING (§3.2.10), interface added advises and interface
  removed breaks (§3.2.3).
- **Renames, duplicates and direction** — a vanished field that returns under a new name is
  reported as `BP-Field-Renamed`, or `BP-Field-Rename-Guess` when the pairing is only a
  candidate; two members of one name are counted before name-keyed comparisons
  (`BP-Duplicate-Member`); `AllowSubTypes` and `MaxStringLength` are judged by direction,
  because rejecting values breaks a consumer while widening does not.
- **Release facts** — deprecation and replacement readings (`BP-Deprecation-*`,
  `BP-Type-Replaced*`, §14.2, §11.2.6), and Conformance Unit / Profile changes recognised by
  BrowseName in the companion namespace (`BP-CU-*`, `BP-Profile-*`) so they are detected
  without loading the OPC UA base nodeset.
- **Namespace release metadata** compared across releases (§11.1, §11.3) on the namespace entry,
  and version claims compared on their numeric core (`models/version.py`): OPC spells one
  release twice (`Version` display beside `ModelVersion` SemVer), so a re-spelled release
  reports nothing and `BP-Namespace-VersionDrift` fires only on claims naming different
  releases. Two documents disagreeing about one namespace are reported
  (`BP-Namespace-MetadataConflict`) instead of silently merged.
- **Release reuse verdict** — `--release-verdict` answers per NamespaceUri whether a release may
  reuse it or must publish a versioned one (§3.3, §11.3); `--baseline` points at a split-export
  manifest or a registry of published URIs, and without one the verdict says *baseline unknown*
  instead of guessing. A not-reusable verdict exits 1.
- **Waivers** — `--waive <rule-id>`, `--waiver-file` and `--accept-breaking` mark findings
  instead of deleting them, so severity, rule id and reason stay visible and only the gate
  reads the marker. Advisory and information findings are waivable; breaking findings are not,
  because waiving one would let a published NamespaceUri carry a break (§11.3).
- **Best-practices lint** — `validate --best-practices` judges a single model against §2–§15
  (19 checks) and reuses the diff's rule ids. Its findings are advisory/information and never
  change an exit code.
- **Impact by identifier** — `impacted_nodes` lists identifiers and `impacted_labels` the human
  labels; `impact_count` stays exact while a report lists at most `--impact-limit` (50 by
  default); `--context` counts consumers that live outside the two compared files; inheritance
  is followed three hops deep instead of every generation.
- **Diff inputs and scoping** — each side may be a NodeSet file *or* a split-export bundle (a
  directory or its `manifest.json`); `--namespace`, `--exclude-namespace` and `--node-class`
  scope both sides, and `--reduced-export` reads nodes whose namespace the export declares as a
  `RequiredModel` as externalized (§11.2) rather than removed (§3.2.16).
- **Contract markers** — JSON gained `schema_version` and `paper`; split-export `manifest.json`
  gained `schema_version` plus the release metadata of each namespace, which is what
  `--baseline` reads back (§11.1, §11.3).
- **Documentation** — the whitepaper source, the best-practices work plan, the clause↔rule
  alignment table, the extended semantic-diff document, an expose write-up and the UI concept
  with its mockup screens.
- **Tests** — seven test files added (`best_practices_rules`, `lint`, `waivers`, `version`,
  `json_contract`, `reduced_export`, `release_gate_checklist`) bringing the suite to 674 tests;
  the release-gate checklist now drives the CLI over real documents, and the JSON contract test
  pins the report keys. `pytest` measures branch coverage, so the untested half of an `if/else`
  counts as untested.

### Changed

- `--fail-on-breaking` now fails on blocking **namespace** findings too — a moved NamespaceUri
  or a removed namespace used to be reported as totals only and never gated.
- `impacted_nodes` changed meaning: identifiers instead of labels. Consumers that read labels
  must switch to `impacted_labels`. The same BrowseName in two namespaces is now two nodes, so
  impact totals can rise.
- `summary.breaking_changes` counts node findings and namespace findings; it is no longer equal
  to the length of the `breaking_changes` array.
- `external:` URIs are stored in their canonical spelling (trailing `/`, OPC 10000-5). A
  dependency spelled without the slash used to match nothing and silently externalize nothing;
  it now matches, so reduction output can be smaller than before.
- An unmatched `--namespace` is an error instead of a report that says "No semantic differences
  found" and exits 0. An unmatched `--exclude-namespace` is a note on stderr.
- A failing gate states why on stderr (`Returning exit code 1: …`) before exiting.
- `--output` creates missing parent directories, so a CI job may write `dist/diff.html`.

### Fixed

- One identifier move is reported once. Re-numbered nodes were compared against their new
  identifier while references, base types, interface sets and method declarations still carried
  the old one, so a single move also read as a detached child, a hierarchy move, a datatype
  change and a signature change.
- `HasArgumentDescription` / `HasOptionalInputArgumentDescription` are documentation about an
  argument (§5), not a contract reference: they now report as information, so a documentation-only
  edit no longer fails a release gate.
- An inconsistent re-declaration of one identifier no longer aborts the diff; the merge keeps the
  first declaration and the report states the conflict as an advisory `BP-Merge-Conflict`.
- Renumbered pairs carry pairing confidence (`exact` / `heuristic`), so a guessed pairing is
  visible to a reviewer instead of silent.

### Scope of this release

The tool judges semantic structure and best-practice rules. It does not certify OPC UA
conformance, and it does not verify runtime value/datatype compatibility or server behaviour.

## Earlier releases

`0.1.0-alpha`, `0.1.1-alpha` and `0.2.0-alpha` predate this changelog: the linker, reduction,
external dependency handling, split export and the first semantic diff shipped in them. See the
[README](README.md) for the current feature set and the tag history on GitHub.
