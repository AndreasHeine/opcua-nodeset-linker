/**
 * Measure the same synthetic NodeSets the native benchmark generates, but inside Pyodide.
 *
 * The fixtures come from `scratch/bench/` (written by
 * `scripts/benchmark_nodesets.py`), so native and Pyodide timings describe identical
 * bytes and identical engine code.  Nothing here estimates numbers: every value is
 * measured, and the report is written to `scratch/bench/pyodide.json` next to the native
 * report so the two can be compared.
 */
import { readFile, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { loadPyodide } from "pyodide";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = join(ROOT, "..");
const VENDOR = join(ROOT, "public", "vendor");
const BENCH = join(REPO, "scratch", "bench");
const WHEELS = [
  "decorator-5.2.1-py3-none-any.whl",
  "typing_extensions-4.15.0-py3-none-any.whl",
  "annotated_types-0.7.0-py3-none-any.whl",
  "typing_inspection-0.4.2-py3-none-any.whl",
  "pydantic_core-2.41.5-cp313-cp313-pyemscripten_2025_0_wasm32.whl",
  "pydantic-2.12.5-py3-none-any.whl",
  "pyyaml-6.0.2-cp313-cp313-pyemscripten_2025_0_wasm32.whl",
  "networkx-3.4.2-py3-none-any.whl",
  "lxml-6.0.2-cp313-cp313-pyemscripten_2025_0_wasm32.whl",
  "opcua_nodeset_linker-1.0.0b0-py3-none-any.whl",
];

const sizes = (process.argv[2] ?? "1000,10000,50000,100000").split(",").map(Number);

const started = Date.now();
// `indexURL` is left at its default (the installed `pyodide` package), not the vendored copy in
// `web/public/vendor/`: Pyodide's loader takes a Node-specific fast path for its own install
// directory, but falls back to a dynamic `import()` for any other `indexURL`, which Node's strict
// ESM/CJS ambiguity check refuses for `pyodide.asm.js` (it mixes `require()` and top-level
// `await`).  The two copies are the same pinned version and byte-identical (verified with `fc
// /b`), so this measures the exact bytes the browser build ships, just loaded a different way.
const pyodide = await loadPyodide();
const initMs = Date.now() - started;

let wheelBytes = 0;
pyodide.FS.mkdirTree("/wheels");
pyodide.FS.mkdirTree("/bench");
pyodide.FS.mkdirTree("/out");
for (const wheel of WHEELS) {
  const bytes = await readFile(join(VENDOR, "wheels", wheel));
  wheelBytes += bytes.length;
  pyodide.FS.writeFile(`/wheels/${wheel}`, bytes);
}
const uaBase = await readFile(join(REPO, "tests", "data", "ua_base.xml"));
pyodide.FS.writeFile("/bench/ua_base.xml", uaBase);

const installStart = Date.now();
await pyodide.runPythonAsync(`
import sysconfig, zipfile
from pathlib import Path
site = Path(sysconfig.get_path("purelib"))
site.mkdir(parents=True, exist_ok=True)
for wheel in sorted(Path("/wheels").glob("*.whl")):
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(site)
`);
const installMs = Date.now() - installStart;
const heapAfterInstall = process.memoryUsage().rss;

const ENGINE = `
import json, hashlib, time
from pathlib import Path
from nodeset_linker.config import LinkerConfig
from nodeset_linker.diff.api import compare
from nodeset_linker.exporter import export
from nodeset_linker.pipeline import LinkerPipeline
from nodeset_linker.ports import NodeSetSource
from nodeset_linker.utils.schema import validate_nodeset_document

NAMESPACE = "http://bench.local/ua/"

def run(size, roots, stream):
    nodesets = [f"/bench/bench-{size}.xml", "/bench/ua_base.xml"]
    selectors = (
        [f"namespaceUri={NAMESPACE}"] if roots == "namespace" else ["browseName=BenchRootType"]
    )
    config = LinkerConfig(
        nodesets=nodesets, mode="STRICT", roots=selectors,
        external=["http://opcfoundation.org/UA/"], validate_before_export=True,
    )
    started = time.perf_counter()
    pipeline = LinkerPipeline(config, NodeSetSource(nodesets, "bench", stream=stream))
    pipeline.load()
    parse_ms = (time.perf_counter() - started) * 1000.0
    started = time.perf_counter()
    result = pipeline.run(export_output=False)
    analyze_ms = (time.perf_counter() - started) * 1000.0
    started = time.perf_counter()
    exported = export(result.model, result.retained, f"/out/bench-{size}-{roots}.xml",
                      external=result.external)
    export_ms = (time.perf_counter() - started) * 1000.0
    document = Path(exported).read_bytes()
    started = time.perf_counter()
    schema = "ok"
    try:
        validate_nodeset_document(document)
    except Exception as exc:
        schema = f"refused: {type(exc).__name__}: {str(exc)[:180]}"
    schema_ms = (time.perf_counter() - started) * 1000.0
    stats = result.statistics
    return {
        "size": size, "roots": roots, "parse_mode": "stream" if stream else "dom",
        "nodes": stats.original_nodes, "retained": stats.retained_nodes,
        "removed": stats.removed_nodes, "external": stats.external_nodes,
        "validation_errors": len(result.validation.errors),
        "parse_ms": round(parse_ms, 1), "analyze_ms": round(analyze_ms, 1),
        "export_ms": round(export_ms, 1), "schema_ms": round(schema_ms, 1),
        "output_bytes": len(document), "export_sha256": hashlib.sha256(document).hexdigest(),
        "schema_check": schema,
    }

def diff(size):
    started = time.perf_counter()
    report = compare(f"/bench/bench-{size}.xml", f"/bench/bench-{size}-v2.xml", impact=True)
    diff_ms = (time.perf_counter() - started) * 1000.0
    summary = report.diff.summary()
    gate = report.gate(fail_on_breaking=True)
    text = report.json_text()
    return {
        "size": size, "diff_ms": round(diff_ms, 1),
        "breaking": summary["breaking_changes"], "advisory": summary["advisory_changes"],
        "info": summary["info_nodes"], "added": summary["added_nodes"],
        "removed_nodes": summary["removed_nodes"], "modified": summary["modified_nodes"],
        "gate": gate.status, "exit_code": gate.exit_code,
        "json_bytes": len(text),
        "json_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }
`;
await pyodide.runPythonAsync(ENGINE);

const rows = [];
function writeReport() {
  const report = {
    pyodide_runtime: "0.29.5 (wasm32, python 3.13.2)",
    init_ms: initMs,
    install_ms: installMs,
    wheel_bytes: wheelBytes,
    node_rss_after_install_mb: Number((heapAfterInstall / 1048576).toFixed(1)),
    node_rss_final_mb: Number((process.memoryUsage().rss / 1048576).toFixed(1)),
    rows,
  };
  return writeFile(join(BENCH, "pyodide.json"), `${JSON.stringify(report, null, 2)}\n`);
}

for (const size of sizes) {
  pyodide.FS.writeFile(`/bench/bench-${size}.xml`, await readFile(join(BENCH, `bench-${size}.xml`)));
  pyodide.FS.writeFile(`/bench/bench-${size}-v2.xml`, await readFile(join(BENCH, `bench-${size}-v2.xml`)));
  for (const [roots, stream] of [["subtree", false], ["namespace", false], ["namespace", true]]) {
    const json = await pyodide.runPythonAsync(`json.dumps(run(${size}, ${JSON.stringify(roots)}, ${stream ? "True" : "False"}))`);
    rows.push(JSON.parse(json));
    // Written after every row, not just at the end: a run killed partway through (the adversarial
    // namespaceUri shape takes tens of minutes at 50k/100k) still leaves every measured row on disk.
    await writeReport();
  }
  const diffRow = JSON.parse(await pyodide.runPythonAsync(`json.dumps(diff(${size}))`));
  rows.push(diffRow);
  await writeReport();
  const rss = process.memoryUsage().rss;
  console.log(
    `${size} ${rows.at(-2).roots}/${rows.at(-2).parse_mode} nodes=${rows.at(-2).nodes} ` +
      `retained=${rows.at(-2).retained} parse=${rows.at(-2).parse_ms}ms ` +
      `analyze=${rows.at(-2).analyze_ms}ms export=${rows.at(-2).export_ms}ms ` +
      `schema=${rows.at(-2).schema_ms}ms check=${rows.at(-2).schema_check} ` +
      `diff=${diffRow.diff_ms}ms rss=${(rss / 1048576).toFixed(1)}MB`
  );
}

console.log(`wrote ${join(BENCH, "pyodide.json")} (init ${initMs}ms, install ${installMs}ms)`);
