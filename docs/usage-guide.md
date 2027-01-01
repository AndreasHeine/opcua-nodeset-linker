# Usage Guide

This guide walks through a complete reduction using the two small NodeSets included with
the repository. They are demonstration fixtures, not a substitute for testing your own
models and target OPC UA stack.

## 1. Install

From the repository root, create and activate a virtual environment, then install the project:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

The CLI command is `nodeset-linker`. If PowerShell does not find it, confirm that the
virtual environment is activated.

## 2. Choose NodeSets and roots

The example configuration is [examples/config.yaml](../examples/config.yaml):

```yaml
nodesets:
  - tests/data/ua_base.xml
  - tests/data/machinery.xml

mode: STRICT

roots:
  - browseName=MSSControllerType
  - nodeid=nsu=http://opcfoundation.org/UA/Machinery/;i=2200

output: out/reduced.xml
```

The two input documents declare 80 nodes in total. The roots select a controller type and a
Machinery instance. The second root uses a namespace URI rather than `ns=1`: namespace indexes
belong to individual documents and may differ between NodeSets.

For your own model, replace `nodesets` with paths to your source files and choose roots that
identify the nodes your application needs. Common selectors include `browseName=`, `nodeid=`,
`namespaceUri=`, and `typeDefinition=`. A `namespaceUri=` selector takes the full namespace URI
and matches it exactly — a trailing slash is optional, a partial suffix is not accepted. A
`typeDefinition=` selector includes the type and instances that declare it.

## 3. Preview the reduction

Run analysis first. This reports what would be retained without writing an output file:

```powershell
nodeset-linker analyze examples/config.yaml
```

For the included example, the analyze summary shows:

```text
nodes: 80 declared → 60 retained / 20 removed / 0 external
reduction: 25.0%
```

The `stats` report carries the same numbers under `original_nodes`, `retained_nodes`,
`removed_nodes` and `reduction_percent`. With external dependencies, `external_nodes` is shown
separately and is not included in `removed_nodes`. The counts satisfy
`original_nodes = retained_nodes + removed_nodes + external_nodes`, and the reduction percentage
is `removed_nodes / (original_nodes - external_nodes) * 100` (zero for an empty baseline).
Retained counts include nodes added by CUSTOM rules; removed counts include successful exclusions.
Externalization alone does not count as reduction.

Review the namespace report, dependency origins, and validation findings before linking. If
the result does not contain the functionality you need, adjust the roots or retention mode
and analyze again.

To find out why a particular node is in the result (or why it was removed), ask for an
explanation:

```powershell
nodeset-linker explain --node JobStateEnum examples/config.yaml
```

## 4. Write the reduced NodeSet

Once the preview looks right, create the output:

```powershell
nodeset-linker link examples/config.yaml
```

The example writes `out/reduced.xml`. You can override the configured output path:

```powershell
nodeset-linker link examples/config.yaml --output out/controller.xml
```

The linker validates the reduced semantic model before export. An error blocks the write;
warnings are reported but do not by themselves prevent export.

### Split namespace export

Replace `output:` with an `export:` block to select the output strategy. These settings are
mutually exclusive; old configurations keep their existing behavior.

```yaml
export:
  mode: split
  directory: out/split

external:
  - http://opcfoundation.org/UA/
```

For the small fixtures, choose a Machinery-owned root such as `browseName=JobDataType`
when externalizing UA. A root whose own NodeId belongs to an external model is rejected.
This configuration produces `out/split/Machinery.xml` and `out/split/manifest.json`.
The complete example is [examples/config_split.yaml](../examples/config_split.yaml).

Use an absent or empty output directory. A non-empty directory is refused, including one
from an earlier export; select a fresh directory rather than relying on stale-file cleanup.
Documents and the manifest are staged together before publication. No existing files are
overwritten by split export.

```powershell
nodeset-linker analyze examples/config_split.yaml
nodeset-linker link examples/config_split.yaml --output out/split
```

`analyze` reports planned filenames without creating files. `--output` overrides the
directory in split mode, and continues to override the file in merged mode. To use the new
configuration shape for merged output:

```yaml
export:
  mode: merged
  file: out/reduced.xml
```

The defaults within an `export:` block are `mode: merged`, `file: out/reduced.xml`, or
`directory: out` when `mode: split` is selected. Neither setting changes the semantic
reduction. Each retained node is written exactly once according to its NodeId namespace
URI, not the source filename or BrowseName namespace. Empty and externalized namespaces
produce no XML file. Retained UA declarations produce `UA.xml` when UA is not externalized.

Filenames use sanitized URI tails (for example `Machinery/Jobs/` becomes `Jobs.xml`).
Windows device names are escaped, long names are shortened, and case-insensitive
collisions receive deterministic URI-hash suffixes. The URI remains the authoritative
identity; consumers should read the manifest rather than infer identity from filenames.

The manifest has this shape:

```json
{
  "schema_version": "1.0",
  "export_mode": "split",
  "namespaces": [
    {
      "uri": "http://opcfoundation.org/UA/Machinery/",
      "output_file": "Machinery.xml"
    }
  ],
  "dependencies": {
    "http://opcfoundation.org/UA/Machinery/": [
      "http://opcfoundation.org/UA/"
    ]
  },
  "external_models": ["http://opcfoundation.org/UA/"]
}
```

`schema_version` versions this shape: keys are added over time, never renamed or dropped, so a
reader ignores keys it does not know. The split manifest schema is shipped at
[`src/nodeset_linker/data/split-manifest.schema.json`](../src/nodeset_linker/data/split-manifest.schema.json).
A namespace entry also carries the release metadata the
namespace declared — `alias`, `version`, `publication_date`, `model_version`, `xml_schema_uri` —
which is what `diff --release-verdict --baseline <bundle>` reads back to tell whether a URI was
already published (§11.1, §11.3). The same bundle is a `diff` input: `diff old.xml out/split/`
compares a release against the namespace-split export that replaced it.

Dependencies are direct uses of other namespaces in retained references, reference types,
typed attributes, datatype fields, tracked value identifiers, or qualified BrowseNames.
They include external targets but not transitive closure or unused source-header
requirements. Inverse references can create cycles: this is not a guaranteed load order.
The namespace report exposes the same URI-keyed `namespace_dependencies` and a URI-to-file
`output_files` mapping, while retaining the existing count and dependency fields.

Each XML file has its own namespace/server index tables, relevant aliases, an owned model
entry and relevant `RequiredModel` entries, preserving known version information. Namespace
metadata objects and subset properties remain ordinary nodes: they are preserved only
when retained and are never copied to another namespace or synthesized by split export.

`validate` and `stats` accept the split bundle directory (or its `manifest.json`). Validation
loads every namespace file as one semantic model; with `--schema`, it also checks each XML file
individually:

```powershell
nodeset-linker validate out/split --schema tests/data/schema/UANodeSet.xsd
nodeset-linker stats out/split
```

The validator treats dependencies stated as `RequiredModel` entries as external when their
declarations are not part of the bundle. To require `model.unresolved_targets() == []`, load all
external provider NodeSets alongside the split outputs. That method deliberately reports external
targets as unresolved when providers have not been loaded. Always test importing with the intended
OPC UA stack; a stack that loads documents sequentially may need dependency ordering or multi-pass
loading.

## 5. Validate and inspect the output

Run semantic validation and also provide the NodeSet XSD to check the XML structure:

```powershell
nodeset-linker validate out/reduced.xml --schema tests/data/schema/UANodeSet.xsd
```

The schema check confirms that the document matches that XSD; it does not certify complete
OPC UA conformance. The validator also has a defined scope and does not check every
specification rule. Test the exported file with the OPC UA application or server that will
consume it.

The best-practice lint pass over OPC 11030 *Best Practices for Companion Models* runs on the
same model with `--best-practices`:

```powershell
nodeset-linker validate out/reduced.xml --best-practices
```

It reports naming (§2.1 - §2.6), BrowsePath uniqueness once case is ignored (§2.1.4), the file
name and `NamespaceUri` conventions (§2.4, §2.5), StatusCode definitions outside the base
specification (§4), the optional-field limit and the AllowSubTypes/optional combination of a
Structure (§7.9), mandatory self-containing declarations (§7.10), `NamespaceIndex` values written
into text (§13.3), and extra fields on audit-event subtypes (§15). Every finding is advisory or
information and prints the rule slug it came from; none of them change the exit code, because a
best-practice violation is not a modelling error. The lint slug vocabulary is mostly distinct
from the diff report's — the two registries share only `BP-Naming-PascalCase` and
`BP-Filename-Convention` — so a lint slug does not necessarily name a diff rule. The Python
entry point is `lint_model(model)` from `nodeset_linker.lint`, which returns a `LintReport`.

Inspect the exported node and namespace counts with:

```powershell
nodeset-linker stats out/reduced.xml
```

### Reading a large NodeSet

`diff`, `validate` and `stats` accept `--stream`, which reads each document node by node instead of
building a DOM tree first, so peak memory tracks the nodes the document declares rather than the
bytes of XML on top of them:

```powershell
nodeset-linker diff old.xml new.xml --stream
```

Streaming is a memory strategy, not a relaxation: the same hardened parser options apply (entity
and DTD declarations stay unresolved, no network access), and the 64 MiB cap is enforced *while
reading*, so the refusal is the same one the document-wide path gives. In the library the choice is
`parse_nodeset(path, stream=True)`, `load_nodesets(paths, stream=True)` or the `stream=True`
argument of `NodeSetSource` / `BundleSource`; `cap` raises or lowers the byte limit and is enforced
the same way. A document above the default cap parses only when a caller passes a larger `cap`.

## 6. Compare two model versions

`diff` answers "what changed in this information model" on the semantic model, not on the XML.
Compare a vendor release against its predecessor, or a reduced export against its source:

```powershell
nodeset-linker diff out/reduced.xml tests\data\machinery.xml --impact
nodeset-linker diff release-1.4.xml release-1.5.xml --json --fail-on-breaking
```

Because identity is `(namespaceUri, identifier, serverUri)`, reordering the file, re-exporting it,
or letting the exporter reassign `NamespaceIndex` values reports `No semantic differences found.`;
a node whose identifier changed alone appears under *Renumbered nodes*, and a node that gains or
loses a `ServerUri` — an identifier pointing into another server's address space — appears as a
removal plus an addition, because it is a different node.

Either side can be a **split-export bundle** instead of a single file: a directory holding
`manifest.json`, or that manifest itself. Its namespace files are loaded as one model, so
`diff release-1.4.xml out/split/` compares a vendor release against the namespace-split export
that replaced it. A directory without a manifest, or a manifest naming files that are not there,
fails with a message instead of guessing.

Datatype changes show readable names with identifiers, for example
`DataType: String (i=12) -> Double (i=11)`. Loaded BrowseNames (or DisplayNames) take
precedence; canonical namespace-zero datatype names are available offline when Core is
externalized. Unknown identifiers stay as identifiers rather than receiving guessed names.
Custom datatype identifiers retain their namespace URIs, so identically named datatypes
from different models remain distinguishable. The same labels are used for variables,
variable types, structure fields, and union alternatives in console, Markdown, HTML,
and JSON reports (including JSON `old`/`new` strings and breaking-change reasons).
Datatype attributes are compared through their resolved identifiers, not again as raw XML
attribute spellings: changing `String` to the equivalent `i=12` is not a semantic change.
Reference targets use the same name-and-identifier labels, with an `(inverse)` suffix
for inverse references, including when a standard datatype target is externalized.

The report separates added, removed, modified and renumbered nodes, changes per node (references,
BrowseName, DisplayName, Description, modelling rule, datatype, Structure fields, Enum and
OptionSet values, Union alternatives), namespace totals, and the breaking subset:

```
Summary
  nodes: 18 → 18
  added: 1   removed: 1   modified: 0
  breaking: 1
  release verdict: breaking changes require review
  total impact: 1 node

Removed nodes
  JobDataType [DataType, ns=Machinery, i=2001]
    impact: MachineStatusStructure

Breaking changes
  JobDataType [i=2001]: DataType removed
    affects: 1 node
```

`--impact` names the nodes that depend on each change by walking the dependency graph backwards;
JSON reports those dependents as identifiers (`impacted_nodes`) and keeps the readable names
(`impacted_labels`), because the same BrowseName in two namespaces is two different nodes.
`--impact-limit N` bounds how many names an entry lists (default 50) while the count stays exact.
`--context <file>` adds a consumer model to that walk — a sibling companion spec, or the spec whose
nodes this release externalized — so dependents outside the two compared files are counted too; it
is opt-in and repeatable. Subtype inheritance is followed for three generations only, since removing
a base type would otherwise list its entire subtype forest. `--breaking` prints only the changes a
consumer could fail on; breaking findings that are additions appear in the Breaking list only, not
under *Added nodes*. `--no-advisory` hides the advisory findings from the report (they are still
counted in the summary and can gate with `--fail-on-advisory`) — including the advisory rule a
namespace entry cites, while that namespace's totals and metadata deltas stay, because those are
facts a release note states. `--reduced-export` states that the
new file is a Linker export: nodes whose namespace the export declares as a `RequiredModel` were
externalized, so they are reported as information, not as removals.

`--namespace <uri>`, `--exclude-namespace <uri>` and `--node-class <class>` scope the comparison.
They filter **both** models, so what is left out is not reported at all rather than looking like a
removal, and the release metadata of a filtered namespace is filtered with it (§11.1). A namespace
filter accepts the NamespaceUri or the alias the report shows — the declared `Alias` when the
document carries one, else the tail of the URI, so `http://opcfoundation.org/UA/DI/` and `DI` are
the same filter; a node class is one of `Object`, `Variable`, `ObjectType`, `VariableType`,
`DataType`, `Method`, `ReferenceType`, `View`, `Interface`. An unknown class is an explicit error,
and so is a `--namespace` neither side declares — filtering both models to nothing would otherwise
read as a clean release. An `--exclude-namespace` that matches nothing only notes on stderr.

Two input documents that declare the same identifier with different semantics do not abort the
diff: the merge keeps the first declaration and the report states the loss as an advisory
`BP-Merge-Conflict` finding naming both documents (§3.2.17). A reduction never tolerates such a
conflict, because exporting a model that silently dropped a declaration would publish a contract
nobody declared.

`--markdown` and `--html` render the same report for a pull request or a release note, and
`-o <file>` writes it — creating the parent directory when it does not exist yet. The HTML report
folds each node section into one collapsible block per namespace; console and Markdown stay flat.

Every finding carries a severity and a rule id: **BREAKING** means a consumer could fail,
**ADVISORY** is worth reviewing, **INFO** is a fact with nothing to fix.
`--fail-on-breaking` exits 1 when any BREAKING finding is present, so a pipeline can gate on it;
ADVISORY and INFO never gate unless `--fail-on-advisory` is passed explicitly:

```yaml
- run: nodeset-linker diff old.xml new.xml --json --fail-on-breaking
```

```
Summary
  nodes: 18 → 18
  added: 1   removed: 1   modified: 0
  breaking: 1
  release verdict: breaking changes require review
  advisory: 2
  waived: 1
```

A waiver accepts a finding without deleting it. The report still lists it with its severity, rule
id and a `[waived]` marker plus a *Waivers* block; only the gate reads the marker:

```bash
nodeset-linker diff old.xml new.xml --waive BP-Namespace-VersionDrift
nodeset-linker diff old.xml new.xml --waiver-file waivers.json --fail-on-advisory
```

`BP-Namespace-VersionDrift` only fires when the display `Version` and the comparable `ModelVersion`
name *different* releases. One release spelled twice — `Version="1.04.0"` beside
`ModelVersion="1.4.0"` — is what OPC companion specs publish on purpose (OPC 10000-6 Annex F.2), and
it reports nothing. A `ModelVersion` that is not valid SemVer is a separate advisory,
`BP-Namespace-ModelVersionSyntax`.

`waivers.json` is a JSON array, or `{"waivers": [...]}`, of `{rule, namespace?, node?, reason}`:

```json
[
  {"rule": "BP-Namespace-VersionDrift", "namespace": "Machinery",
   "reason": "the drift is corrected in the next release"}
]
```

`namespace` matches the URI or the alias, `node` the BrowseName or the identifier, and the reason
becomes `waived_by` in JSON. INFO and ADVISORY findings can be waived; a BREAKING finding cannot,
so a waiver naming one prints `waiver ignored` and the gate still exits 1. `--accept-breaking`
acknowledges breaking findings instead: the gate passes, the report header states the
acknowledgement, and each breaking finding carries `"waived": true` with
`"waived_by": "--accept-breaking"`.

The release verdict answers the question a gate cannot: may consumers keep importing the same
`NamespaceUri`? Record what is published in a manifest and ask against it:

```json
{"namespaces": [{"uri": "http://opcfoundation.org/UA/Machinery/", "version": "1.0.1"}]}
```

```bash
nodeset-linker diff old.xml new.xml --release-verdict --baseline manifest.json
```

A namespace that only grew compatibly is reported as **reusable**; one carrying a breaking change
against its published version is **not reusable — publish `V2/`** (OPC 11030 §11.3), and the
command exits 1. Acknowledging a break with `--accept-breaking` does not change that answer: the
remedy is a new namespace, not a waiver.

### What a failing run reports

A human gets prose; a CI job gets a record. With `--json`, every failure writes one JSON object to
**stderr** — stdout stays exactly the report payload, so a consumer parses the report and the
failure separately:

```json
{"kind": "gate", "message": "Returning exit code 3: blocking breaking changes found.",
 "exit_code": 3, "severity": "breaking", "rule_id": "BP-Declaration-Removed", "gate": "breaking"}
```

`kind` is one of `usage`, `parse`, `validation`, `export`, `waiver`, `gate`. A `gate` record adds
`gate` (`breaking` / `advisory` / `release`) and the rule id of the first blocking finding, which is
how a wrapper tells the three gates apart on the legacy exit code. The exit-code contract stays
stable: 1 for any failure by default, and with `--exit-codes-v2` 2 = input/usage, 3 = breaking,
4 = advisory, 5 = release verdict — `0` still means nothing gated. `--exit-codes-v2` is opt-in so
existing pipelines keep seeing 1; switch to it when you want the gates distinguishable.

`--verbose` prints the library's log records (dropped references, class-illegal attributes that are
omitted, tolerated merge conflicts, scoping) on stderr. The library logger is silent unless a caller
configures it, so importing `nodeset_linker` never prints anything and report artifacts stay
byte-identical.

## Optional: declare an external dependency

If the consuming application already provides a model such as the OPC UA Core model or DI,
you can configure its ModelUri under `external:` so its declarations are not included in the
export. References to that model remain, and the consuming application must load the external
model as well.

```yaml
external:
  - http://opcfoundation.org/UA/DI/
```

Only externalize models that the consumer really supplies. The linker does not invent a
missing `RequiredModel` declaration when the source metadata does not contain one; check the
external-dependency diagnostics and confirm the exported file works with the consuming stack.
See [Dependency Resolution](dependency-resolution.md#external-dependencies) for details.

## Retention modes

Use `STRICT` when you want to keep reachable optional as well as mandatory nodes. `RUNTIME`
can omit explicit optional declarations. `OPTIONAL_AWARE` keeps the same nodes as `STRICT`
but classifies dependencies in reports. `CUSTOM` applies configured `retain:` and `exclude:`
rules. See [the README](../README.md#retention-modes) for their behavior and constraints.

## Running as a one-shot container job

The repository ships a `Dockerfile` that builds the library and the CLI into an image with the
runtime dependencies only — no dev extras, no test data, no examples. It runs as a non-root user
against a mounted directory and the entrypoint is `nodeset-linker` itself, so a CI step is one
command and one exit code:

```powershell
docker build -t nodeset-linker .
docker run --rm -v "$PWD:/work" nodeset-linker diff old.xml new.xml --json --fail-on-breaking
```

The contract is deliberately non-interactive and JSON-first:

- stdout is the artifact when `--json`, `--markdown` or `--html` is requested; stderr carries the
  failure record (`kind`, `message`, `exit_code`, plus `rule_id`, `severity` and `gate` when they
  apply) in `--json` mode, so a wrapper reads *which gate fired* without parsing prose.
- The exit code is the verdict: 0 when nothing blocks, 1 for any failure, or with
  `--exit-codes-v2` 2 usage, 3 breaking, 4 advisory and 5 release verdict.
- `--verbose` adds library log records on stderr and never touches the artifact, so a JSON report
  stays byte-identical with and without it.
- Nothing writes outside the mounted directory unless a `--output` path or an export destination in
  a config file points there.

Size the container by the input, not by the process: a document above 64 MiB is refused
(`nodeset_linker.utils.xml.MAX_XML_BYTES`), checked before parsing and — with `--stream` — while
reading. A DOM parse holds that document plus the domain objects it converts; `--stream` converts
and releases node element by node, so peak memory tracks the nodes rather than the XML on top of
them. 512 MB is comfortable for one large pair; use `--stream` for a pair near the cap:

```powershell
docker run --rm -m 512m --memory-swap -1 -v "$PWD:/work" nodeset-linker diff old.xml new.xml --stream --json
```

## More detail

- [Reduction Example](reduction-example.md) traces the example through merge, graph
  construction, dependency closure, retention, validation, and export.
- [Dependency Resolution](dependency-resolution.md) describes selectors, traversal rules,
  retention, validation, and external models.
- [Architecture](architecture.md) documents the implementation layers and data model.
- [Best-Practices Alignment](best-practices-alignment.md) reconciles each OPC 11030 clause with
  the rule the code actually applies.
- [the README](../README.md#semantic-diff-diff) lists which diff changes count as breaking.
