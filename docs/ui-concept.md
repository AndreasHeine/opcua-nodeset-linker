# UI Concept — Browser-Driven, Guided Interface for the NodeSet Linker

A concept for a web frontend that runs **entirely in the browser**: the user creates a workspace,
imports NodeSet XML files by drag & drop or the file picker, configures roots and retention policy,
reviews analysis and diff, and downloads the reduced NodeSet — no server, no install, no upload.

The UI is a **guided process**, not a dashboard: every step states what is missing before the next
step is possible, and nothing dead-ends (a failed import shows a diagnosis, not a blank screen).

Status: **concept / design proposal**. The browser app is not built; this document is the design
reference and specifies the whole shape as text: a German wizard with real browser file import, live
closure, validation, diff and Blob downloads, one screen per wizard step (§4.1). An earlier operable
mockup and its seven screen captures were removed from the repository; nothing below points at files
that no longer exist.

The **CLI half of this concept is implemented** (shipped on `main`): the guided summaries, the
closing status line, the detail levels, the report modes, the previews and the onboarding listed in
§2.2. The UI is therefore a *renderer for an existing contract*, not a new design — §2.2 is the
parity list to keep in sync whenever a CLI behaviour changes.

Client-side XML parsing is allowed here only as a **preview tier** — see §2 for the engine boundary
that keeps the Python engine authoritative for the exported artifact and for CI. A preview is a
usability aid, never the production frontend.

---

## 1. Design goals

| Goal | Meaning in practice |
| --- | --- |
| Browser-only, no install | The whole flow works from one HTML file: import, analyse, diff, export. Nothing leaves the device. |
| Guided process | Steps 1–8 in order; a persistent gate line says what blocks progress; completed steps stay navigable. |
| Semantic, not textual | Every screen shows information-model facts (nodes, namespaces, dependencies, breaking changes) — never raw XML as the primary UI. |
| Explainability first | The tool's core promise is *"why does this node exist?"*. The hop chain is visible, not just counts. |
| Mobile-first | Designed at 360 px width first; desktop is an extension, not the reverse. |
| Review-friendly | A release reviewer on a phone must read the breaking list and approve/waive it in two taps. |
| One contract with CI | Configuration travels as `LinkerConfig` JSON; the authoritative run is the Python engine, so a UI result and a CI gate cannot disagree. |
| No silent model edits | The UI changes **configuration**, not the model. Manual node deletion stays out of scope; retention decisions go through modes and custom rules. |
| Memory-honest | Large companion-spec sets are bounded and releasable; the app never accumulates documents silently (§5). |
| Works offline too | CI artifacts (diff JSON/HTML) stay readable without the app (§9). |

## 2. Architecture

```
Browser (SPA, TypeScript + Vite) — wizard shell, all screens
   │
   ├─ Preview tier (JS worker)      instant feedback while configuring
   │     parse UANodeSet → namespace index → merge → closure → validation → diff
   │     purpose: chip resolution, counts, blocking findings before the export
   │
   └─ Authority tier (Python engine) the artifact and the CI verdict
         nodeset_linker ── config/schema.py      (LinkerConfig ↔ UI form)
                       ── pipeline.py            (analyze / run)
                       ── explain/explainer.py   (why a node is retained)
                       ── diff/                  (SemanticDiff, apply_impact)
                       ── exporter/              (merged file, split bundle + manifest)
         transport: Pyodide/WASM worker in the browser  ·  or `nodeset-linker serve` on localhost
```

Two shapes, same frontend:

* **Browser-only (primary)** — everything on the device. Preview tier answers interactively; the
  final export/diff runs in the Python engine inside a worker (Pyodide/WASM) so byte-determinism and
  the CLI semantics are preserved. No network at all.
* **Local server (`nodeset-linker serve`)** — the frontend talks to a thin FastAPI wrapper over the
  same layers on `localhost`. Chosen when the WASM build is unavailable, for very large bundles, or
  when the user wants the exact interpreter rather than a bundled build.
* **Hosted service (optional later)** — spec offices and reviewers; jobs run in an isolated workspace,
  uploads kept per workspace, never shared. Not required for the everyday flow.

### 2.1 Engine boundary

What each tier may decide. The preview tier must never produce an artifact:

| Concern | Preview (JS) | Authority (Python) |
| --- | --- | --- |
| Parse XML, resolve `ns=`/`nsu=` indexes | yes (for display and chip counts) | yes |
| Root selector resolution | yes | yes |
| Closure / retained set / reduction counts | yes, approximate (subset of rules) | yes, definitive |
| Validation errors and warnings | yes, advisory | yes, blocking gate for export |
| Semantic diff and impact | yes, a subset of the engine rules | yes, `SemanticDiff` + `apply_impact` |
| Exported NodeSet, manifest, SHA-256 | **no** — downloads only after the authority run | yes |
| Release note Markdown/HTML | no | yes (`render.markdown_text`, `render.html_text`) |
| Result state (`Status:` line) and exit reason | advisory only | yes — `cli/main.py::_render_status` |
| Root / policy / split previews | yes | yes (`RootResolver.preview`, `RetentionEngine.policy_preview`) |

Handoff: the wizard serialises its state to a `LinkerConfig` document (`roots`, `mode`,
`external_models`, `custom_rules`, `export_mode`, `validate`, `subset_markers`). The authority tier
re-reads the imported files from the browser's File handles — no re-typing, no server round-trip.
Errors map to the existing exception types (`ParseError`, `ResolutionError`, `ValidationError`,
`DuplicateNodeError`, `ExportError`) and keep the CLI's human phrasing plus a suggested fix.

One shared artifact is still missing (§12): the config has no published JSON Schema, no
`config validate` command and no `--print-effective-config`. `init` writes a loadable template, but the
UI form validator and the strict Pydantic loader are separate implementations, so they can drift —
a schema generated from `config/schema.py` is what makes the two ends of the handoff provable.

Optional hosted/serve REST surface (unchanged from the earlier concept, maps 1:1 to existing
objects): `POST /configs`, `POST /runs/{id}/analyze`, `POST /runs/{id}/link`,
`GET /runs/{id}/explain?q=…`, `GET /runs/{id}/graph?namespace=&depth=&limit=`, `POST /diff`,
`GET /diff/{id}/markdown|html`, `POST /validate`, `GET /runs/{id}/artifacts`.

### 2.2 CLI contract the UI must mirror (implemented)

Each row is a shipped CLI behaviour and the screen that renders the same fact. A UI result and a CI
run must use the same words, the same detail level and the same verdict.

| CLI behaviour | Where | UI counterpart |
| --- | --- | --- |
| Closing result line: `Status: PASSED` / `PASSED WITH WARNINGS` / `FAILED` / `INDETERMINATE` / `REVIEW REQUIRED` / `BLOCKED` | every console command (`analyze`, `link`, `diff`, `validate`, `stats`, `explain`); `INDETERMINATE` is validate-only, `REVIEW REQUIRED`/`BLOCKED` the diff gate | the gate line (§3) and the diff banner (§3.7) use the same state words, localized |
| Exit codes: legacy `1`; opt-in `--exit-codes-v2` → 0 success, 2 input/usage, 3 breaking, 4 advisory, 5 release verdict | `diff --exit-codes-v2` | the app shows the *reason*, not the number; a `serve`/WASM run returns the same five states |
| Detail levels: `--quiet` = one result line; `analyze --verbose` adds the namespace report + dependency tree; a global `--verbose` prints library log records on stderr for any command | `analyze`, `link`; the group option | single-line toast / default screen / collapsible detail pane — one tier each |
| Report modes: `--summary-only` (console *and* JSON), `--show-values` reveals raw `<Value>` XML | `diff` | headline banner alone; instance values expand on request; JSON keeps full values |
| Machine formats stay clean — `Status:` never appears in JSON, Markdown or HTML | `diff --json\|--markdown\|--html` | exported artifacts carry no UI chrome |
| Progress: spinner only on an interactive terminal; plain lines when piped | `analyze`, `link` | per-file progress ("3/12 Dateien geparst"), never spinner-only (§5) |
| Identifiers printed verbatim: markup escaped, long URIs never hard-wrapped | validation and lint findings | `overflow-wrap:anywhere`, copyable, markup-like text escaped (§4) |
| Previews before any write: `RootResolver.preview(selectors)`, `RetentionEngine.policy_preview()`, the *Planned split output* panel of `analyze` | resolver, retention, pipeline | step 3 chip resolution, step 4 rule-hit counts, step 8 file list (§3.3, §3.4, §3.8) |
| Next-step hints: `analyze` ends with the exact `link` command, `link` ends with `validate` + `stats` | the `Next` section | the gate line names the next action (§3) |
| External dependencies carry a *Consumer action* line | `analyze`, `link` | hatched tile states "vom Consumer bereitzustellen" (§3.5) |
| Onboarding: `init` writes a loadable starter config and refuses to overwrite; `examples` lists each demo with its command; `scripts/run_examples.py` runs all four end to end | `init`, `examples` | *Workspace anlegen* and *Demo-Nodesets laden* (§3.1) map to these |
| `--output` means different things: `link -o` = export destination (file or split directory), `diff -o` = the report file, parent dirs created | `link`, `diff` | the export screen labels which artifact each field writes (§3.8) |
| Config errors name the YAML spelling the user typed; a missing input says what to pass | config loader, `diff`/`validate`/`stats` | inline form errors and the diagnosis panel (§3.2) |

The UX review asked for a four-line final block — `Status` / `Operation` / `Artifacts` / `Next`. The
CLI now ships all four: a headline block (the operation and its counters), the `wrote` artifact lines,
a `Next` section, and a closing `Status:` line — on every console command. The UI renders the same
four lines from the same parts and keeps the CLI's closing state words:

| Line | Source in the CLI | Rendered by the UI |
| --- | --- | --- |
| `Status` | `Status:` closing every console command | banner + gate line, localized |
| `Operation` | the headline block (`Analysis complete` / `Link complete` / `Summary`) | *analyzed* / *linked* / *validated* / *compared* |
| `Artifacts` | `wrote …` lines, `output_files`, `manifest_path` | artifact list with counts (§3.8) |
| `Next` | the `Next` section of the analyze/link summaries | gate line naming the next action (§3) |

One grammar covers all commands: a section title at column 0, entries indented two spaces, details
four — the shape the console diff report writes. Counter labels are lowercase (`nodes:`, `breaking:`,
`validation:`). Cards (`Panel`) decorate only the headline and the external-dependency block, and only
on an interactive terminal; piped and CI output stays border-free, and a written report is byte-identical
to the console text apart from colour.

Machine formats stay clean: `Status:` never appears in JSON, Markdown or HTML, so an artifact never
carries UI chrome (§2.2).

## 3. Information architecture — the wizard

```
1 Workspace  → 2 Import  → 3 Roots  → 4 Policy  → 5 Analyse  → 6 Erklären  → 7 Diff  → 8 Export
                 (optional)                                   (optional)
```

| Step | Completes when | Gate text when blocked |
| --- | --- | --- |
| 1 Workspace | name/release set | "Noch kein Workspace — Schritt 1." |
| 2 Import | ≥ 1 parsed file | "Nodesets importieren (Schritt 2)." |
| 3 Roots | ≥ 1 resolved root | "Mindestens einen Root wählen (Schritt 3)." |
| 4 Policy | closure computed | "Analyse rechnen (Schritt 4 → 5)." |
| 5 Analyse | closure + validation | validation errors: "N Validierungsfehler — Export blockiert." |
| 6 Erklären | closure available | — (read-only step) |
| 7 Diff | a second version imported | breaking: "N breaking changes (Diff)." |
| 8 Export | validation passed | "Export blockiert — Validierung." |

Rules of the flow:

* Steps are reachable by tapping any **completed** step; forward jumps only where prerequisites hold.
* Changing roots, mode or external models recomputes the closure immediately and re-gates.
* Steps 6 and 7 are optional and never block export.
* One status vocabulary (§2.2): *PASSED*, *PASSED WITH WARNINGS*, *FAILED*, *REVIEW REQUIRED*,
  *BLOCKED*. The UI adds no sixth word, even where the CLI words its summary differently.
* Every failure carries a diagnosis panel (§3.2), never a bare error toast.
* A **Zurücksetzen** action in step 1 releases every parsed document (§5).

### 3.1 Step 1 — Workspace
Name, release/version label, mode preset. Two entries: *Workspace anlegen* and *Demo-Nodesets laden*
(one-click sample: UA base + Machinery, root `browseName=MSSControllerType`, UA set as external).
Workspace metadata goes into the exported reports so a reviewer can tell which release was reduced.

### 3.2 Step 2 — Import
Drop zone plus a file-picker button (keyboard-equivalent of the drop). Multiple files, companion
specs together. Per file: node count, declared namespaces, source filename. Invalid XML or a
non-`UANodeSet` root is reported per file with the parser's first line, and the step stays usable.
Re-importing the same filename replaces its previous version — it never accumulates (§5).
The diagnosis panel reuses the CLI's phrasing and its suggested fix, including the unknown-node
recovery hint: "Kein Knoten passt zu 'Nope'" plus the two forms that do work — a BrowseName, and a
full `nsu=…;i=…` NodeId when a BrowseName is reused across namespaces (§2.2).

### 3.3 Step 3 — Roots
Chip input with the selector grammar `browseName=`, `nodeid=`, `expandedNodeId=`, `namespaceUri=`, `typeDefinition=`.
Each chip resolves against the merged namespace-Uri table and shows *gelöst* or a reason:
*deutlich mehrere Knoten — mit NodeId auflösen*, *keine Übereinstimmung*, or
*ns=-Index ist dokument-lokal — nodeid= mit nsu=… verwenden*. Document-local `ns=` is rejected as
identity, matching the resolver (§13). A root that sits inside an externalized namespace is warned
before analysis (mirrors `_reject_external_roots`). The engine already answers this screen:
`RootResolver.preview(selectors)` returns the matched nodes per selector, so chips resolve before any
closure is computed. Not yet implemented engine-side (§12): a chip does not report *how many* nodes a
bare `browseName=` matched when the count is high, and it does not report two roots overlapping each
other.

### 3.4 Step 4 — Policy
* **Mode** — segmented control `STRICT | OPTIONAL_AWARE | RUNTIME | CUSTOM`.
* **Custom rules** (CUSTOM only) — `retain:` / `exclude:` rows over
  `namespace=`, `browseName=`, `nodeclass=`, `modellingrule=`; chips show each rule and its kind.
* **External models** — ModelUri chips; consumers must provide these namespaces, and they are
  excluded from the export and shown hatched in the namespace bars.
* **Export mode** — merged single file vs split per namespace (applied in step 8).
* **Policy preview** — the target is four numbers per run, as the review asked: nodes retained by a
  retain rule, nodes excluded, excluded nodes *repaired* because a mandatory dependency pulled them
  back, and exclude rules that matched nothing. `RetentionEngine.policy_preview()` reports
  `added_by_custom`, `excluded`, `dropped` and `rules_matched`, so the rule rows show a hit count;
  the repair and no-match counts are not computed yet (§12).

### 3.5 Step 5 — Analyse
* **Stat tiles**: original → retained → removed → reduction %, external nodes as a separate
  hatched tile ("vom Consumer bereitzustellen"), invariant `original = retained + removed + external`
  in the tooltip.
* **Detail tiers** mirror the CLI (§2.2): the tiles are the default, the namespace report and the
  dependency-origin tree are the `--verbose` tier inside a collapsed panel, and a one-line result
  mirrors `--quiet`.
* **Namespace panel**: bar per namespace (declared vs retained), `subset` / `extern` / `voll` badge.
* **Validation panel** — three levels, named the way the CLI names them (§2.2): *semantic* (always),
  *schema* (only when a UANodeSet.xsd was supplied), *best practices* (opt-in review findings). Each
  level says whether it ran or was not requested. Errors first with a blocking badge, warnings
  collapsible; the blocking state disables the export button and names the reason ("hängt im Export",
  "nicht im Modell").
* **Strict has no UI equivalent yet** (§12): the CLI's `--strict` turns semantic *warnings* into
  failures, which matters for `isNamespaceSubset` and external-model warnings. Until the UI offers it,
  a run with warnings is shown as *PASSED WITH WARNINGS*, never as passed.
* **Graph**: namespace-scoped SVG, capped view (§5), NodeClass colour, dashed navigation-only edges,
  plus a keyboard-navigable text alternative.

### 3.6 Step 6 — Erklären
Search by browse name or NodeId. Result card shows the hop chain as a horizontal rail
(`MSSControllerType → JobManagementType → CurrentJob → JobDataType → JobStateEnum`) with origin and
dependency kind; ambiguous names become selectable NodeId chips instead of an error; a removed node
says *entfernt (nicht von einem Root erreichbar)*. Each hop is tappable → explains that hop.

### 3.7 Step 7 — Diff (the release-review flow)
Drop zone for the new version (single file or bundle) plus *Demo-Diff laden*. Identity is
`(namespaceUri, identifier, serverUri)`, so XML order and index renumbering never produce noise.
* **Headline banner**: `N brechende Änderungen` (red) / `kein semantischer Unterschied` (green),
  plus `Hinweis: N` and `Information: N` counts beside it. The banner carries the CLI's closing state
  (`REVIEW REQUIRED`, `BLOCKED`, `PASSED`) so the reviewer sees the verdict, not only the counts.
* **Severity first**: buckets before node groups, as the CLI layout now renders them; the collapsed
  view is `--summary-only`, which is headline plus counts only.
* **Three buckets** — **Brechend** (a consumer could fail; blocks the release), **Hinweis** (should
  be reviewed), **Information** (a fact, nothing to fix). Each finding shows its rule chip
  (`BP-NodeId-Immutable` …), the node, old→new and the affected count.
* **Impact grouped by namespace**, with an exact count and a capped preview (`--impact-limit 50`).
* **Instance values stay hidden** unless asked: the CLI hides raw `<Value>` XML without
  `--show-values`, this screen expands it on click. JSON keeps the full value.
* **Waive** is offered on Hinweis and Information only, with a required reason that becomes
  `waived_by`. A brechende finding is never waivable: the reviewer confirms the release instead
  (`Breaking changes bestätigen`, the UI of `--accept-breaking`), and the confirmation stays visible
  in the report and the JSON.
* **Groups** by namespace, collapsible; added/removed shown as counts with a severity label.
* **Renumbered** as `old id → new id` with a warning badge (identifier moves are breaking —
  `docs/semantic-diff.md` §7.1) — roadmap for both tiers.
* **Metadata block**: version / publication date / `RequiredModel` deltas, marked *Hinweis* or
  *Information* as the engine reports them.
* **Release verdict**: `weiterverwendbar` / `nicht weiterverwendbar — V2/ veröffentlichen`
  against the stored baseline (§11.3); a confirmation never turns a verdict into *weiterverwendbar*.
* **Release note**: Markdown / HTML from the authority tier, JSON preview from the preview tier.

### 3.8 Step 8 — Export
Validation gate shown again, then real downloads via `Blob`:
* merged: `<workspace>-reduced.xml`;
* split: `manifest.json` plus one file per namespace, listed with node counts;
* `<workspace>-reports.json`: workspace metadata, mode, external models, roots, statistics,
  namespace subsets, validation, and retention origins.
The file list is shown **before** writing, mirroring the *Planned split output* panel of `analyze`
(§2.2). Two destinations are distinct and must be labelled separately, as the CLI help now says: the
export destination (`link -o`, a file for merged or a directory for split) and the report file
(`diff -o`), whose parent directories are created on demand.
The artifact list shows what was written; the authority tier adds SHA-256 so a reviewer can verify
byte identity across runs (export is deterministic). A destination that cannot be written is refused
with the reason, never silently pruned.

## 4. Mobile-first layout

**Breakpoints:** `xs < 640`, `sm 640–960`, `md 960–1280`, `lg > 1280`.

* `xs/sm`: single column; a **progress bar** for steps 1–8; bottom nav for completed steps;
  secondary info in collapsible sections; tables degrade to stacked cards; gate line sits above nav.
* `md`: two columns (content + side panel).
* `lg`: three panes — step rail / content / detail (node explanation or diff side-by-side).

Touch rules:

* tap targets ≥ 44 × 44 px, ≥ 8 px spacing between adjacent targets;
* no hover-only affordance: the drop zone always has a visible file-picker button;
* `env(safe-area-inset-*)` respected for nav and the gate line; viewport meta `viewport-fit=cover`;
* long identifiers (`nsu=http://…;i=2401`) wrap with `overflow-wrap:anywhere` and are copyable;
* pull-to-refresh disabled inside the app shell; screen switching by nav/stepper, not swipe;
* content resizes to 200% zoom without clipping.

### 4.1 Wireframes

The earlier mockup shipped one rendered screen per wizard step; its PNGs were removed with it. The
ASCII sketches below are the layout contract the implementation must keep.

Phone (~360 px), step 2 Import:

```
┌──────────────────────────────┐
│ Machinery Demo · v1.0.0  ⋯   │  header
├──────────────────────────────┤
│ 1 ▸ 2 ● 3 ○ 4 ○ 5 ○ 6 ○      │  progress (tap any completed step)
├──────────────────────────────┤
│ ┌──────────────────────────┐ │
│ │  Nodesets hier ablegen   │ │  drop zone (44 px)
│ │  [Dateien auswählen]     │ │  keyboard equivalent
│ └──────────────────────────┘ │
│ machinery.xml   8 Knoten, 1 NS │
│ ua_base.xml     6 Knoten, 0 NS │
├──────────────────────────────┤
│ Diagnose                 ▾   │
│  umati.xml: XML ungültig     │
├──────────────────────────────┤
│ Importiert: 2 Dateien        │  gate line
├──────────────────────────────┤
│ Workspace │ Import │ Roots │  │  bottom nav (completed steps)
│ Analyse   │ Export │       │  │
└──────────────────────────────┘
```

Desktop (≥ 1280 px), step 5 Analyse — three panes:

```
┌ Steps ─┬── Analyse ────────────┬── Detail ─────────┐
│ 1 ✓    │ 71 → 51 → 20 (28.2%) │ JobStateEnum      │
│ 2 ✓    │ [Original][Retained]  │ retained          │
│ 3 ✓    │ [External 4956]       │ MSSControllerType │
│ 4 ✓    │ ── namespaces ──      │  → JobManagement… │
│ 5 ●    │ UA      4956 ▒▒▒ ext  │  → CurrentJob     │
│ 6 ○    │ Machinery 71 ▓▓░ 51   │  → JobDataType    │
│ 7 ○    │ ShowCase  15 ▓░  15   │  → JobStateEnum   │
│ 8 ○    │ ── validation ──      │ (origin, DATATYPE)│
│        │ ✓ passed, 2 warnings  │                   │
└────────┴───────────────────────┴───────────────────┘
```

## 5. Memory and large-bundle rules

Companion-spec sets grow, and browser memory is a real ceiling. These rules are part of the concept,
not implementation details:

* **Replace, never append** — re-importing a file with the same name replaces its previous version;
  `state.files` must not grow per import round.
* **Release file handles** — the file input's value is cleared after reading so the `FileList`/`File`
  objects are not retained; object URLs are revoked right after the download.
* **Zurücksetzen** — the only way to hand large XML back to the browser: clears models, closure,
  diff, roots, rules and rendered panels.
* **Drop parsed DOM early** — the parsed document is kept only while the export needs the original
  elements; after the authority run, keep the semantic nodes and release the DOM (§5 roadmap).
* **Parse off the main thread** — parsing and closure in a worker; a tens-of-MB UA base must not
  freeze the wizard.
* **Bounded views** — graph ≤ 60 visible nodes in the earlier mockup, ≤ 300 in production, namespace-scoped;
  lists paginated, warnings capped.
* **Persist only configuration** — IndexedDB stores workspace configs, roots, modes, rules, baselines
  — never the imported XML; the user re-imports files, keeping memory and privacy bounded.
* **Progressive feedback** — per-file progress and a cancellable import; a bundle of many specs shows
  "3/12 Dateien geparst" rather than a spinner.
* **Named phases** — the authority tier reports the same stages the CLI performs, so a long run never
  looks frozen: `NodeSets laden` → `Roots lösen` → `Closure bauen` → `Validieren` → `Diff rendern`.
  A spinner is a terminal-only affordance; piped and CI output stays plain lines (§2.2).

## 6. Design system

**Tokens (CSS custom properties):**

```css
--bg, --bg-elevated, --fg, --muted, --border
--accent          /* primary action */
--ok              /* validation passed / no changes / retained */
--warn            /* warnings, navigation-only deps */
--bad             /* breaking changes, blocking validation, unresolved chips */
--mono            /* NodeIds, filenames, values */
--radius, --space-1..6
```

**Semantic colour rules** (one vocabulary for reviewers; colour never alone):

| Meaning | Colour | Also encoded as |
| --- | --- | --- |
| breaking / blocking | red | bold label + icon |
| warning | amber | icon |
| ok / identical / retained | green | icon |
| mandatory dependency | filled chip | "Mandatory" text |
| optional dependency | outlined chip | "Optional" text |
| external model | neutral hatched badge | "vom Consumer bereitgestellt" |
| navigation-only | dashed | dashed pattern in graph |
| subset namespace | outlined badge | "subset" text |

**Type:** system-ui stack; headings `clamp()` scaled; body 16 px min on mobile; monospace only for
identifiers and values. **Dark mode:** `prefers-color-scheme`, tokens swapped; contrast ≥ 4.5:1 body,
≥ 3:1 large text and borders. **Motion:** ≤ 200 ms, `prefers-reduced-motion` removes graph animation.

**Components:** wizard stepper + gate line, chip input, segmented control, drop zone with diagnosis,
node card, hop rail, namespace bar row, finding row, diff banner, artifact list, empty/skeleton/error
states, toast + inline form errors.

## 7. Accessibility

* WCAG 2.2 AA: contrast, focus rings, logical tab order, skip-link, landmarks per step.
* Wizard semantics: `aria-current="step"` on the active step, completed steps announced, gate line in
  an `aria-live="polite"` region so blocking states are read out.
* Every result set has a text/list alternative next to any visualization — the dependency chain as
  ordered text, the graph as a keyboard-navigable node list.
* Drop zone needs a keyboard path (file picker button + Enter on the input), never drag-only.
* Form errors linked via `aria-describedby` and repeated in a summary panel; colour-only signals
  always carry text.
* Reports (Markdown/HTML) are plain semantic HTML — usable without CSS.

## 8. Internationalization

German is the design's surface language; production ships `en`/`de` with English default. OPC UA terms stay
untranslated (BrowseName, NodeClass, ModellingRule). Strings live in a flat dictionary keyed by
finding **rule id**, so a localized UI sentence, a localized release note and the CI message share one
identity. Gate texts are short and imperative, and name the next action.

## 9. Offline and CI-friendly artifacts

Two things must survive without the app:

1. **Static HTML diff report** — self-contained (already how `render.html_text` works), and it now
   ships a `<nav>` jump bar with a per-section anchor (`Breaking changes` → `#breaking-changes`) plus
   `<details>` folding per namespace, so a reviewer on a phone opened from CI can jump straight to the
   bucket. A sticky severity summary, namespace-level navigation, copy-NodeId buttons and search are
   still gaps (§12).
2. **JSON artifact + viewer** — `diff --json` and the reports JSON can be re-opened in the wizard
   (a "Bericht laden" entry in step 1/7) to re-render findings offline after the CI job and after a
   hosted workspace expired. `--json --summary-only` is the small dashboard payload (header and
   counts only); the reload entry accepts either payload, and a summary-only one re-renders the banner
   without findings. Report reload is not built yet — roadmap.

## 10. Suggested stack

* SPA: TypeScript + Vite (Svelte or React), plain CSS custom properties — no heavyweight UI kit.
* Preview tier: TypeScript modules in a Web Worker (`parse → merge → closure → validate → diff`).
* Authority tier: Pyodide/WASM build of `nodeset_linker`, or `nodeset-linker serve` over the same
  layers; the pipeline is synchronous, so jobs run in a worker and stream the named phases (§5) via
  SSE/worker messages.
* Graph rendering: SVG; layout computed where the tier runs; optional WebGL for > 1000 nodes later.
* Downloads: `Blob` + `URL.createObjectURL` with prompt revoke; ZIP via a streaming writer for splits.
* Persistence: IndexedDB for configs, roots, modes, rules and stored baselines (roadmap §7.5 in
  `docs/semantic-diff.md`); never raw XML.
* Auth for hosted mode: per-workspace tokens, uploads isolated per workspace.

## 11. Phasing

| Phase | Scope | Notes |
| --- | --- | --- |
| P0 | Wizard shell + steps 1–4 and 5 with the JS preview tier | The earlier browser mockup proved the flow and the gate rules; the previews the chips and rule rows need already exist in the engine (§2.2). |
| P1 | Explain + Roots resolution parity, diagnosis panel | Highest user value: explains retention. `RootResolver.preview` and the concise config/explain errors are done CLI-side, so this is rendering, not design. |
| P2 | Authority tier (WASM or `serve`) for validation, diff and export | Preview becomes advisory; artifact and CI verdict come from Python. The status line and its closing states (§2.2) are the transport contract. |
| P3 | Diff screen: rule ids, impact, waive allow-list, renumbering, metadata deltas | Severity-first layout, namespace-grouped impact and value gating already shipped CLI-side; the roadmap items in `docs/semantic-diff.md` remain. |
| P4 | Graph view (namespace-scoped, capped, layout off main thread) | Expensive; after scoping exists. |
| P5 | Persistence (IndexedDB), baselines, JSON report reload, hosted mode | Multi-spec registry workflows and PR comments. |

## 12. Known gaps (deliberate, not design flaws)

* Preview rules are a subset of the Python engine: no renumbering pairing, no version/`RequiredModel`
  metadata diff, no `<Extensions>`/RolePermissions comparison, impact by label not identifier.
* Waives are shown but not persisted. The CLI has the file form (`diff --waiver-file waivers.json`,
  `{rule, namespace?, node?, reason}`) and `--accept-breaking`; a preview build has neither, so the UI
  cannot produce a waiver file a reviewer can commit, and a *Brechend* confirmation is display-only.
* No bundle/manifest import in step 7 — only single files in the preview tier, even though the CLI compares a
  split-export bundle (`manifest.json` or its directory) as the model it replaced.
* Graph capped at 60 nodes, no neighbour expansion; no SHA-256 on artifacts.
* German only; no report reload; parsing runs on the main thread.
* No phase reporting: the CLI spins one message on a terminal and says nothing when piped; the app has
  neither phases nor per-file progress (§5).
* No `--strict` equivalent: the UI gates on validation *errors* only, while the CLI can also turn
  warnings into failures — relevant for subset and external-model warnings (§3.5).
* Root preview reports matches, not counts or overlaps: a bare `browseName=` that matches hundreds, or
  two roots covering the same subtree, is not surfaced (§3.3).
* Policy preview reports `added_by_custom`, `excluded`, `dropped` and `rules_matched`; the
  repaired-by-mandatory-dependency and matched-nothing counts the screen promises are not computed (§3.4).
* HTML report navigation stops at jump links and namespace folding: no sticky severity summary, no
  namespace navigation, no copy-NodeId, no search/filter (§9).
* No published config schema, no `config validate`, no `--print-effective-config`: `init` writes a
  template, but UI form validation and the Pydantic loader remain separate (§2.1).
* No stale-destination listing and no `--force`: a split export refuses a non-empty directory with the
  entry count, and no UI/CLI action cleans it — deliberate, since a silent overwrite conflicts with the
  "no silent model edits" non-goal (§13).

## 13. Explicit non-goals

* No manual node editing or "delete this node" button — retention decisions belong to modes and
  custom rules, so the reasoning stays explainable.
* No full address-space browser — the UI is about reduction, dependencies and release deltas, not
  runtime server browsing.
* Namespace **indexes are never identity**: `ns=` is a document property; identity is
  `(namespaceUri, identifier, serverUri)`, and a `nodeid=` selector carrying a bare `ns=` index
  is rejected.
* Client-side parsing is allowed **only** in the preview tier. The exported NodeSet and the CI
  verdict always come from the Python engine — this replaces the earlier blanket "no client-side
  parsing" rule.
* No forced upload to a server: browser-only mode keeps files on the device; hosted mode is opt-in.

## 14. Related documents

* [Semantic Diff — extended documentation & roadmap](semantic-diff.md)
* [OPC 11030 v1.03.03](spec/OPC-11030-v1.03.03.md) — the whitepaper the severities derive from; a finding
  cites its clause, so the diff screen can gate BREAKING and keep ADVISORY/INFO non-gating
* [Architecture](architecture.md) — layer boundaries the UI must respect
* [Usage Guide](usage-guide.md) — the CLI workflows the UI mirrors
* [README](../README.md) — CLI commands and report formats
