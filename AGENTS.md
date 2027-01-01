# AGENTS.md — `opcua-nodeset-linker`

Python 3.12+ library + Click CLI (`nodeset-linker`) that reduces OPC UA NodeSets, validates them and
diffs two semantic models. `src/nodeset_linker/` is the only package; hatchling exposes
`nodeset-linker = nodeset_linker.cli.main:main`.

## Environment (Windows, easy to get wrong)

- Run everything through the venv from the repo root: `.venv\Scripts\python.exe`,
  `.venv\Scripts\nodeset-linker.exe`.
- The global Windows Store Python has a **stale installed `nodeset_linker` (0.1.1-alpha)**: plain
  `python` imports that copy, not `src/`. It fails loudly for the diff layer but *silently* for modules
  the old copy still has — including `scripts/check_official_nodesets.py`, whose imports resolve in the
  stale build and still print PASS/FAIL. Never verify a change outside `.venv`. `nodeset-linker
  --version` prints the build that actually ran, so a stale build is visible rather than green.
- CLI output needs `set PYTHONIOENCODING=utf-8` (`→`/box-drawing crash cp1252; `§` is fine).
- Avoid `findstr`/`tail`/`grep` pipelines and `python -c "..."` in this shell (quoting breaks); write a
  throwaway probe script in the temp dir instead.

## Commands

```bash
.venv\Scripts\python.exe -m pytest --no-cov -q                    # 971 tests, ~95s
.venv\Scripts\python.exe -m pytest tests/test_diff.py::TestCli -q # one file/class/test
.venv\Scripts\python.exe -m ruff check src tests scripts
.venv\Scripts\python.exe -m mypy src
```

- `addopts` always enables `--cov --cov-branch --cov-report=term-missing --cov-fail-under=92`; use
  `--no-cov` to iterate (the floor is skipped) and plain `pytest` for the real gate (currently
  ~94%). Branch coverage counts: an untested half of an `if/else` is untested.
- CI = pytest on ubuntu/windows/macOS × 3.12/3.13 (job env sets `PYTHONIOENCODING=utf-8`) plus
  `ruff check src tests scripts` + `mypy src` (3.12, Linux only) and the demo-report freshness job.
  Installs are pinned with `constraints.txt` (`pip install -e ".[dev]" -c constraints.txt`) while
  `pyproject.toml` keeps the floor ranges; refresh the pins with `python -m pip freeze`. Local order
  mirrors it: ruff → mypy → pytest. `mypy` is strict; `lxml.*` stubs are ignored on purpose. Workflow
  actions are SHA-pinned with a `# vN` comment — bump the SHA, keep the comment (Dependabot opens
  weekly PRs for actions and pip).
- `scripts/check_official_nodesets.py` is **manual**, not a test and never in CI: it downloads the
  official OPC UA/DI/Machinery/IA nodesets into `scratch/` (`--ref` must be tag/branch/commit-shaped,
  atomic `.part` write, 30s timeout) and schema+semantically validates both the sources and the output.

## Architecture facts worth knowing before editing

- **XML is never compared.** Identity is `(namespaceUri, identifier, serverUri)`; the parser resolves
  document-local `NamespaceIndex`/`ServerUris` to URIs, so reordered/re-indexed documents diff as
  identical. `diff/engine.py` compares `SemanticModel` objects only.
- **XML enters only through `utils/xml.py`.** Every reader (parser, CLI schema check, official-nodeset
  script, exporter fragments) uses `parse_xml`/`parse_fragment`/`iter_root_children` on the shared
  `SECURE_PARSER_OPTIONS` (no entity/DTD resolution, no network, 64 MiB cap — checked before parsing,
  and while *reading* on the streaming path). Do not add raw lxml
  `parse`/`fromstring`/`iterparse` call sites in `src/` or `scripts/` — the hardening must stay
  unbypassable (`tests/test_streaming_parse.py` scans for them). Tests may parse trusted fixtures with
  the default parser.
- **Export refuses instead of pruning.** `NodeSetExporter.build_document()` records `dropped` identifiers
  and class-illegal `omitted` attributes (`Value` on a non-variable, `InverseName` on a non-reference
  type); `export()` refuses the write when `dropped` is non-empty, so `validate=False` must never become
  silent data loss.
- **`diff/rules.py` is the public contract.** Change kinds map to `RuleVerdict(severity, rationale,
  rule_id, clause)` through `verdict(kind, RuleContext)`. `BP-*` ids and clauses are user-facing (CLI
  `--waive`, waiver files, CI, docs) — keep them stable, add a registry entry, never an ad-hoc verdict in
  the engine. `verdict()` falls back to `_NEUTRAL` (`BP-Change-Neutral`, INFO) for an unknown kind, so a
  mistyped kind silently downgrades: assert the rule id in a test when adding a kind.
- **Namespace findings live on `NamespaceChange`, not the flat breaking list.** Summary/advisory counts
  combine `diff.advisory` with advisory namespace entries (`render.py::_summary_lines`); `--no-advisory`
  hides the rule but keeps namespace facts. Exit-code gates live in `cli/main.py`
  (`blocking_breaking()`, `blocking_namespaces()`, `blocking_advisory*()`): `--fail-on-breaking` stays 0
  for advisories, and a non-reusable release verdict exits 1.
- **Version claims compare on the numeric core** (`models/version.py`): display `Version` (`1.04.0`) next
  to SemVer `ModelVersion` (`1.4.0`) is one release and reports nothing; differing releases are
  `BP-Namespace-VersionDrift` (advisory, never breaking), an invalid `ModelVersion` is
  `BP-Namespace-ModelVersionSyntax`; unparseable values fall back to string compare.
- **Internal identity keys are text, not tuples.** `diff/engine.py` keys hierarchies, moves and reference
  pairing by `namespace␟identifier␟server` (`_IDENTITY_SEPARATOR`, a control character — `|` is legal in
  a string NodeId). User-facing output always spells identifiers with `ExpandedNodeId.as_xml()`, never
  this encoding; `DependencyReportData` JSON keys are `as_xml()` and the human label is in `labels`.
- **Selectors and config are strict.** `namespaceUri=` matches the full URI exactly (trailing slash
  tolerated on either side — suffix matching would select vendor namespaces that merely *end* with it).
  `modellingRule=` takes exact case-insensitive spellings derived from the enum (`None` selects
  rule-less nodes; `NO_RULE`'s *value* is `None` and enum members are truthy, so detect the member, not
  the value). Configs reject unknown keys (`extra="forbid"`), and rule errors name the YAML spellings a
  user types, not the dataclass fields.
- `validate`, `stats` and `diff` accept a split-export bundle directory or its `manifest.json`: namespace
  files load as one semantic model, each file is schema-checked individually. Manifest entries must stay
  inside the bundle directory (`repository/bundle.py`).
- Severity buckets are BREAKING / ADVISORY / INFO; advisories are review hints and must not become
  breaking. Waivers mark findings without deleting them (severity, rule id and a `[waived]` marker stay
  in the report); breaking findings are not waivable.

## Tests and examples

- Tests use fixtures under `tests/data` (`ua_base.xml`, `machinery.xml`, `legacy_namespace.xml`, the XSD)
  via `tests/conftest.py`, not the editable files in `examples/`. Demo configs, generated outputs and
  `examples/demo1/server.py` are not test dependencies.
- `tests/test_property_invariants.py` (hypothesis) and `tests/test_hostile_xml.py` are the invariant and
  hostile-input suites: the properties are re-indexed/reordered/exported copies diffing as identical
  (identity is `(namespaceUri, identifier, serverUri)`, so a generated document spells namespace indexes
  **1..N** — index 0 is the OPC UA namespace, never in the document's own table), and the hostile corpus
  asserts entity bombs, XXE, external DTDs, oversized documents and deep nesting are refused or inert
  through `utils/xml.py` on both the DOM and the streaming path. The sample count drops to 40 when the
  `CI` environment variable is set, so the matrix stays fast; `hypothesis` is a dev extra pinned in
  `constraints.txt`.
- Committed example artifacts are **regenerated by hand** when rules or rendering change:
  `examples/demo3`/`demo4` hold `diff.md`/`diff.json` from
  `nodeset-linker diff <old> <new> --impact --markdown|--json --output ...`. The CI job "Demo
  reports are fresh" regenerates them into a scratch directory and compares byte-for-byte
  (`tests/test_example_artifacts.py`), so a stale artifact fails CI rather than shipping docs that
  contradict the tool — run `scripts/regenerate_demo_reports.py` and fix the README narrative in the
  same pass. Scratch output goes to `out/`, `scratch/` and `misc/` (all git-ignored).

## Docs

- `docs/spec/OPC-11030-v1.03.03.md` is the shipped paper every clause citation refers to; rule rationales cite
  its `§` numbers (e.g. §3.2.11, §11.3). `docs/best-practices-alignment.md` tracks clause ↔ rule coverage
  and `docs/semantic-diff.md` holds the open engineering gaps — update both when adding or re-severitizing
  a rule.
- `docs/semantic-diff.md` is CRLF with **mixed continuation indentation**: §4 bullets continue at 2 spaces,
  §5.1–§5.2 and §7.1–§7.2 at 3, §5.3–§5.8 and §7.3–§7.5 at 4 (one §7.5 bullet at 5). An `oldString` with
  the wrong indent does not match — check the subsection's indent, or replace a single line.

## Git

`main` tracks `origin` (github.com/AndreasHeine/opcua-nodeset-linker). Do not commit or push unless
asked; leave changes in the working tree, and remember new files stay untracked until `git add`.
