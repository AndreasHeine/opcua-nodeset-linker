/**
 * Phase-1 feasibility probe: run the real nodeset_linker engine inside Pyodide
 * (Node build, the same WASM the browser worker loads) against repository fixtures
 * and print the semantic results plus the exported NodeSet, so they can be compared
 * with native Python. No mock semantics: every number comes from the engine.
 */
import { readFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { loadPyodide } from "pyodide";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = join(ROOT, "..");
const VENDOR = join(ROOT, "public", "vendor");
const WHEELS = [
  "decorator-5.2.1-py3-none-any.whl",
  "typing_extensions-4.15.0-py3-none-any.whl",
  "typing_inspection-0.4.2-py3-none-any.whl",
  "annotated_types-0.7.0-py3-none-any.whl",
  "pydantic_core-2.41.5-cp313-cp313-pyemscripten_2025_0_wasm32.whl",
  "pydantic-2.12.5-py3-none-any.whl",
  "pyyaml-6.0.2-cp313-cp313-pyemscripten_2025_0_wasm32.whl",
  "networkx-3.4.2-py3-none-any.whl",
  "lxml-6.0.2-cp313-cp313-pyemscripten_2025_0_wasm32.whl",
  "opcua_nodeset_linker-1.0.0b0-py3-none-any.whl",
];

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
pyodide.FS.mkdirTree("/fixtures");
pyodide.FS.mkdirTree("/out");
for (const wheel of WHEELS) {
  const bytes = await readFile(join(VENDOR, "wheels", wheel));
  wheelBytes += bytes.length;
  pyodide.FS.writeFile(`/wheels/${wheel}`, bytes);
}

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

for (const rel of ["tests/data/ua_base.xml", "tests/data/machinery.xml"]) {
  pyodide.FS.writeFile(`/fixtures/${rel.split("/").pop()}`, await readFile(join(REPO, rel)));
}

const runStart = Date.now();
let result;
try {
  result = await pyodide.runPythonAsync(`
import json, hashlib, sys
from pathlib import Path
import nodeset_linker, lxml.etree
from nodeset_linker.config import LinkerConfig
from nodeset_linker.pipeline import LinkerPipeline
from nodeset_linker.exporter import export
from nodeset_linker.utils.schema import validate_nodeset_document

config = LinkerConfig(
    nodesets=["/fixtures/ua_base.xml", "/fixtures/machinery.xml"],
    mode="STRICT",
    roots=["browseName=MSSControllerType", "namespaceUri=http://opcfoundation.org/UA/Machinery/"],
    external=[],
    validate_before_export=True,
)
result = LinkerPipeline(config).analyze()
stats = result.statistics
validation = result.validation
explanation = result.explainer().explain("JobStateEnum")
export(result.model, result.retained, "/out/reduced.xml", external=result.external)
serialized = Path("/out/reduced.xml").read_bytes()

try:
    validate_nodeset_document(serialized)
    schema = "ok"
except Exception as exc:
    schema = f"refused: {type(exc).__name__}: {str(exc)[:200]}"

external_ids = {n.node_id for n in result.model.iter_nodes() if n.node_id.namespace_uri in result.external}
payload = {
    "engine_version": nodeset_linker.__version__,
    "python": sys.version,
    "lxml": list(lxml.etree.LXML_VERSION),
    "original": stats.original_nodes,
    "retained": stats.retained_nodes,
    "removed": stats.removed_nodes,
    "external": stats.external_nodes,
    "reduction_percent": stats.reduction_percent,
    "validation_ok": validation.ok,
    "validation_errors": [str(f) for f in validation.errors],
    "validation_warnings": [str(f) for f in validation.warnings],
    "roots": sorted(r.as_xml() for r in result.closure.roots),
    "explain": explanation.render(),
    "retained_ids": sorted(n.as_xml() for n in result.retained),
    "removed_ids": sorted(n.as_xml() for n in set(result.model.nodes) - result.retained - external_ids),
    "export_sha256": hashlib.sha256(serialized).hexdigest(),
    "export_bytes": len(serialized),
    "schema_check": schema,
}
json.dumps(payload)
`);
} catch (error) {
  console.error(`engine run failed: ${String(error.message ?? error).slice(0, 400)}`);
  process.exit(1);
}
const runMs = Date.now() - runStart;

console.error(JSON.stringify({ initMs, installMs, runMs, wheelBytes }, null, 2));
console.log(result);
