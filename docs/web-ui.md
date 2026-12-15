# Browser Web UI — Architecture Assessment

Status: **implementation in progress** on `feature/browser-web-ui`. This document records what the
browser app may reuse from the existing engine, what must change, the Pyodide risks that were
measured rather than assumed, and the shape of the frontend and its tests. The visual contract stays
in [`ui-concept.md`](ui-concept.md); the operable visual reference stays
[`ui-mockup-browser.html`](ui-mockup-browser.html).

## 1. The boundary, restated

`ui-concept.md` §2 sketches a JS *preview tier* that re-implements parsing, closure and diff in
TypeScript for instant feedback. The production app does **not** do that. One engine, one semantics:

| Layer | Responsibility |
| --- | --- |
| TypeScript (Svelte) | Wizard state machine, file intake, config form, report rendering, download. It never derives a semantic fact. |
| Web Worker (Pyodide/WASM) | Runs `nodeset_linker` itself: parse, merge, closure, retention, validation, diff, export, reports. |
| Python (`src/nodeset_linker`) | The only place semantics are defined. The CLI and the browser call the same functions. |

Interactive feedback comes from *fast engine calls* (debounced, cancellable), not from a second
implementation. That keeps a UI result and a CI gate unable to disagree, which is the whole point of
§2.2's parity list.

## 2. What the engine already provides

Everything the wizard needs is already reachable without touching the engine's semantics:

| Need | Existing seam |
| --- | --- |
| Load files that live in a browser (MEMFS paths, in-memory bytes) | `nodeset_linker.ports`: `NodeSetSource`, `BundleSource`, `InMemorySource`, `model_source` |
| Reduction + statistics + validation | `LinkerPipeline(config, source)` → `.load()`, `.run()`, `.analyze()`, `LinkResult` |
| "Why is this node retained?" | `LinkResult.explainer()` → `Explainer.explain(query)` / `explain_all()` |
| Diff two models or two bundles | `nodeset_linker.diff.api.compare()` / `diff_bundles()`, `DiffReport.payload/json_text/gate` |
| Release verdict and exit codes | `nodeset_linker.diff.release.gate()` → `GateOutcome(status, exit_code, reason)` |
| Merged file and split bundle + manifest | `exporter.export()` / `export_split()`, `reports/` builders |
| Config as the single contract | `config/schema.py`: `LinkerConfig` (`extra="forbid"`), `load_config` |
| Hardened XML entry | `utils/xml.py` — the only parser entry point, shared by every reader |

No new semantic layer is needed. What is missing is a thin, app-facing **operation API** (§4) and a
JSON Schema for the config form (§5).

## 3. Pyodide feasibility — measured

The hard gate for this design was whether the real engine runs in WASM at all. It does, with the
vendored runtime and wheels, and results are byte-identical to native Python.

Runtime: Pyodide `0.29.5`, Python `3.13.2`, ABI `2025_0`, pinned in `web/vendor-manifest.json` with a
SHA-256 per asset; `web/scripts/vendor.mjs` fetches the runtime files from the installed `pyodide` npm
package and the wheels from the matching Pyodide release, verifying every hash on each run. The blobs
live in `web/public/vendor/` (git-ignored) so a built app needs no CDN.

Installed wheels (from the pinned lock file, so versions cannot drift):
`lxml 6.0.2`, `pydantic-core 2.41.5`, `pydantic 2.12.5`, `annotated-types 0.7.0`,
`typing-extensions 4.15.0`, `typing-inspection 0.4.2`, `pyyaml 6.0.2`, `networkx 3.4.2`,
`decorator 5.2.1`, plus the project wheel `opcua_nodeset_linker-1.0.0b0-py3-none-any.whl`.

Two details that would otherwise bite:

* **`micropip` is avoided.** `networkx` declares `matplotlib`/`numpy` as dependencies, which pulls a
  large download chain. Wheels are unpacked into the site-packages directory instead and installed in
  dependency order with `deps=[]` semantics — the same closure `micropip` would build minus the
  optional heavies.
* **Wheels are named by the lock file.** `pyemscripten_2025_0_wasm32` is the spelling in 0.29.5; the
  older `pyodide_2025_0_wasm32` names do not exist and fail with an opaque `ErrnoError`.

Measured feasibility probe (`web/scripts/poc-run.mjs`) against `tests/data/ua_base.xml` +
`tests/data/machinery.xml`:

| Fact | Native CPython 3.13.14 / lxml 6.1.3 | Pyodide 3.13.2 / lxml 6.0.2 |
| --- | --- | --- |
| original / retained / removed / external | 71 / 52 / 19 / 0 | 71 / 52 / 19 / 0 |
| reduction percent | 26.76056338028169 | 26.76056338028169 |
| validation | ok, 0 errors, 0 warnings | ok, 0 errors, 0 warnings |
| roots | 19 identifiers | same 19 identifiers |
| retained identifiers | 52 | identical set |
| removed identifiers | 19 | identical set |
| explanation render | `JobStateEnum …` | byte-identical text |
| exported file | 19082 bytes, `df659963…f67b` | 19082 bytes, `df659963…f67b` |
| XSD schema validation of the export | ok | ok |

So `lxml.etree.XMLSchema` works in the WASM build — schema validation is available in the browser,
not only natively. The one real difference is the **lxml version** (6.1.3 native vs 6.0.2 wasm), which
is why the parity test compares semantics plus artifact hashes and records the version pair rather
than pretending the builds are identical (§6).

Timing of that probe on this machine (Node build, warm cache): init ≈ 890 ms, wheel install ≈ 145 ms,
engine run ≈ 1100 ms.

## 4. The app-facing operation API (new, thin)

`src/nodeset_linker/app/api.py` exposes one entry per wizard operation and returns a payload the UI
renders verbatim. It adds no semantics — it calls the seams above and shapes the result.

```python
run_operation(request: AppRequest) -> AppResponse
```

* `status` — CLI vocabulary only: `PASSED`, `PASSED WITH WARNINGS`, `FAILED`, `REVIEW REQUIRED`,
  `BLOCKED` (`cli/main.py::_render_status` is the source of these strings).
* `operation` — `load`, `roots`, `reduce`, `validate`, `explain`, `diff`, `export`, `export_split`.
* `summary` — statistics and counts, same fields the CLI prints.
* `findings` — validation and diff findings with rule ids and clause citations.
* `artifacts` — exported file/manifest descriptors, byte size and SHA-256 when the engine produced them.
* `next_actions` — what the wizard may do next, derived from gates, not from UI guesswork.

Execution state (Idle/Running/Completed/Failed/Cancelled) belongs to the worker protocol, **not** to
this payload: a semantic status and a run state are different facts and must stay separate.

## 5. Config schema, generated from the model

The form is generated from `LinkerConfig` via `model_json_schema()` so the UI cannot invent
semantics or drift from validation: unknown keys are refused by `extra="forbid"`, rule spellings are
the ones `config/schema.py` accepts, and `None`/`NO_RULE` handling for `modellingRule` comes from the
enum rather than a UI-side guess. The schema is emitted by a Python test into
`web/src/config/schema.json` (checked in), and the TypeScript types are derived from it — never
hand-written twice.

## 6. Frontend shape

```
web/
  index.html                 CSP: self only, no eval-free wasm streaming via script-src 'self'
  src/app.svelte             wizard shell, 8 steps, gate line
  src/steps/*.svelte         one screen per step, optional steps 6/7 marked optional
  src/state/*.ts             workspace state, invalidation rules, execution states
  src/worker/engine.worker.ts Pyodide adapter + operation dispatch
  src/protocol.ts            typed worker messages: id, operation, payload, state, progress, cancel
  src/i18n/{en,de}.ts        translation keys; identifiers are escaped, never re-parsed
  public/vendor/             pinned runtime + wheels (git-ignored, hash-verified)
  scripts/vendor.mjs         fetch + SHA-256 verification
  scripts/poc-run.mjs        feasibility probe (§3)
  scripts/bench.mjs          Pyodide benchmark (§7)
```

Memory rules that the implementation must honour, because a 100k-node companion spec is the
realistic input:

* replacing the workspace always releases the previous documents and terminates the worker;
* files enter via `File.arrayBuffer()` → MEMFS, never via a retained object URL (URLs are revoked);
* graph and diff views are bounded (`impact_limit` semantics), findings paginate;
* cancellation is cooperative: the worker checks a flag between engine stages, `terminate()` on reset.

## 7. Benchmarks

Both suites measure the same deterministic fixtures, so native and browser numbers describe identical
bytes (`scripts/benchmark_nodesets.py` writes `scratch/bench/*.xml`; `web/scripts/bench.mjs` loads
those files into MEMFS). Sizes: 1k, 10k, 50k, 100k nodes, three shapes — a single `browseName` root,
a whole-namespace `namespaceUri` root (worst case), and streaming vs DOM parsing. Reported per run:
parse, analyze, export, schema validation, output size, peak heap, plus diff timings. Numbers are
appended here from `scratch/bench/native.json` and `scratch/bench/pyodide.json`; nothing is estimated.

## 8. Tests

| Suite | What it proves |
| --- | --- |
| `tests/test_app_api.py` | The operation API: status vocabulary, gate consistency, payload shapes, refusal paths |
| `tests/test_config_schema.py` | The generated schema matches `LinkerConfig` (extra keys refused, rule spellings named) |
| `web/tests/*.test.ts` (vitest) | Wizard state machine: prerequisite gates, invalidation of dependent results, execution states, i18n keys, escaping |
| `web/tests/browser.spec.ts` (Playwright) | The built app against the **real** Pyodide worker: import fixtures, reduce, validate, diff, download — no mocked engine |
| `web/tests/parity.mjs` | Fixture + benchmark parity: semantic fields equal, artifact SHA-256 equal, serialization differences documented (lxml version pair) |

## 9. Known gaps and limits

* Worker startup is ~1 s (init + wheel install) before the first operation; the wizard must show that
  as a boot state, not as a hang.
* MEMFS copies of large documents cost memory in addition to the engine's own structures; the app
  releases documents when replaced and refuses bundles above the parse cap (`utils/xml.py`).
* Split export uses `TemporaryDirectory` + rename; verified in WASM, but a browser worker cannot
  write a directory tree to disk — the bundle is delivered as a ZIP/Blob set instead.
* `lxml` is 6.0.2 in WASM vs 6.1.3 native; identical outputs were measured on the fixtures, but the
  parity test records both versions rather than asserting them equal.
