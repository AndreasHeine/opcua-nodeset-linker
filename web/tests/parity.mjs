/**
 * Native-vs-Pyodide parity: the real engine, run twice against the same fixtures — once under
 * CPython/native lxml (`parity_native.py`), once under Pyodide (the identical Python snippet
 * `poc-run.mjs` uses) — and diffed.  Every semantic field (statistics, retained/removed identifiers,
 * validation, the explanation text, the export's SHA-256) must match exactly: identity is
 * `(namespaceUri, identifier, serverUri)`, not XML bytes, and the export is reproducible byte for
 * byte, so an export hash mismatch is a real regression, not noise.  `lxml` differs between builds
 * (6.1.3 native vs 6.0.2 wasm) and is reported, not asserted.
 */
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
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

/** Fields that genuinely differ by build (lxml ships a different version per platform) or are not
 *  deterministic across runs (the running interpreter's own version string). */
const BUILD_SPECIFIC = new Set(["engine_version", "python", "lxml"]);

function runNative() {
  const outDir = mkdtempSync(join(tmpdir(), "nodeset-linker-parity-native-"));
  try {
    const result = spawnSync(
      join(REPO, ".venv", "Scripts", "python.exe"),
      [join(ROOT, "tests", "parity_native.py"), outDir],
      { encoding: "utf-8" }
    );
    if (result.status !== 0) {
      throw new Error(`native run failed (exit ${result.status}): ${result.stderr}`);
    }
    return JSON.parse(result.stdout);
  } finally {
    rmSync(outDir, { recursive: true, force: true });
  }
}

async function runPyodide() {
  // `indexURL` is left at its default (see `poc-run.mjs`): a custom `indexURL` forces Pyodide's
  // loader through a dynamic `import()` that Node's strict ESM/CJS ambiguity check refuses for
  // `pyodide.asm.js`.  The installed package and the vendored copy are the same pinned version and
  // byte-identical, so this still measures exactly what the browser build ships.
  const pyodide = await loadPyodide();
  pyodide.FS.mkdirTree("/wheels");
  pyodide.FS.mkdirTree("/fixtures");
  pyodide.FS.mkdirTree("/out");
  for (const wheel of WHEELS) {
    pyodide.FS.writeFile(`/wheels/${wheel}`, await readFile(join(VENDOR, "wheels", wheel)));
  }
  await pyodide.runPythonAsync(`
import sysconfig, zipfile
from pathlib import Path
site = Path(sysconfig.get_path("purelib"))
site.mkdir(parents=True, exist_ok=True)
for wheel in sorted(Path("/wheels").glob("*.whl")):
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(site)
`);
  for (const name of ["ua_base.xml", "machinery.xml"]) {
    pyodide.FS.writeFile(`/fixtures/${name}`, await readFile(join(REPO, "tests", "data", name)));
  }
  const json = await pyodide.runPythonAsync(`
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
  return JSON.parse(json);
}

function diff(native, pyodide) {
  const mismatches = [];
  const keys = new Set([...Object.keys(native), ...Object.keys(pyodide)]);
  for (const key of keys) {
    if (BUILD_SPECIFIC.has(key)) continue;
    const left = JSON.stringify(native[key]);
    const right = JSON.stringify(pyodide[key]);
    if (left !== right) mismatches.push({ key, native: native[key], pyodide: pyodide[key] });
  }
  return mismatches;
}

const [native, pyodideResult] = await Promise.all([Promise.resolve(runNative()), runPyodide()]);
const mismatches = diff(native, pyodideResult);

console.log(
  `build difference (expected, not asserted): native lxml ${JSON.stringify(native.lxml)} / python ${native.python.split(" ")[0]}` +
    ` vs pyodide lxml ${JSON.stringify(pyodideResult.lxml)} / python ${pyodideResult.python.split(" ")[0]}`
);

if (mismatches.length > 0) {
  console.error("PARITY FAILED:");
  for (const mismatch of mismatches) {
    console.error(`  ${mismatch.key}: native=${JSON.stringify(mismatch.native)} pyodide=${JSON.stringify(mismatch.pyodide)}`);
  }
  process.exit(1);
}

console.log(
  `PARITY OK: ${native.original}/${native.retained}/${native.removed} nodes, ` +
    `reduction ${native.reduction_percent}%, export ${native.export_bytes} bytes, ` +
    `sha256 ${native.export_sha256}`
);
