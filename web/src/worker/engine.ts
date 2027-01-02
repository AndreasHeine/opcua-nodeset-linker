/**
 * Pyodide adapter: boots the vendored runtime, installs the vendored wheels into the site-packages
 * directory and hands `nodeset_linker.app.run_operation` a JSON request.  No CDN, no micropip
 * dependency resolution (networkx would pull matplotlib/numpy), and no JS semantic engine.
 */
import type { PyodideInterface } from "pyodide";
import type { AppRequestPayload } from "../protocol";

const VENDOR = "/vendor";
/** The engine wheel is built by `scripts/build_wheel.py`-style packaging; see `vendor.mjs`. */
const LINKER_WHEEL = "opcua_nodeset_linker-1.0.0b0-py3-none-any.whl";

export interface Vendored {
  pyodide: string;
  python: string;
  wheels: string[];
  assets: { path: string; bytes: number; source: string }[];
}

export interface EngineInfo {
  engineVersion: string;
  python: string;
  lxml: string;
  runtime: string;
  initMs: number;
  installMs: number;
  wheelBytes: number;
}

/** The Python entry point.  It only forwards to the app API — no semantics live here. */
const SHIM = `
import json
from nodeset_linker.app import AppRequest, run_operation

def _handle(text):
    request = json.loads(text)
    return run_operation(AppRequest(**request)).as_json()

def _info():
    import sys, lxml.etree, nodeset_linker
    return json.dumps({
        "engineVersion": nodeset_linker.__version__,
        "python": sys.version.split()[0],
        "lxml": ".".join(str(part) for part in lxml.etree.LXML_VERSION),
    })
`;

/**
 * The vendored runtime is loaded as a plain URL at runtime: `@vite-ignore` keeps Vite from
 * bundling it, so `public/vendor/` stays the single source of the WASM build offline.
 */
async function loadRuntime(vendor: string): Promise<PyodideInterface> {
  const module = (await import(/* @vite-ignore */ `${vendor}/pyodide.mjs`)) as {
    loadPyodide: (options: { indexURL: string }) => Promise<PyodideInterface>;
  };
  return module.loadPyodide({ indexURL: `${vendor}/` });
}

async function fetchBytes(url: string): Promise<Uint8Array> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return new Uint8Array(await response.arrayBuffer());
}

export async function readVendored(vendor = VENDOR): Promise<Vendored> {
  const report = (await (await fetch(`${vendor}/vendored.json`)).json()) as Vendored;
  if (!Array.isArray(report.wheels) || report.wheels.length === 0) {
    throw new Error("vendored.json lists no wheels — run `npm run vendor` first");
  }
  return report;
}

/** Unpack the pinned wheels plus the engine wheel into the interpreter's site-packages. */
async function installWheels(
  pyodide: PyodideInterface,
  wheels: string[],
  vendor = VENDOR
): Promise<{ ms: number; bytes: number }> {
  const started = performance.now();
  let bytes = 0;
  pyodide.FS.mkdirTree("/wheels");
  for (const wheel of wheels) {
    const data = await fetchBytes(`${vendor}/wheels/${wheel}`);
    bytes += data.length;
    pyodide.FS.writeFile(`/wheels/${wheel}`, data);
  }
  const linkerBytes = await fetchBytes(`${vendor}/wheels/${LINKER_WHEEL}`);
  bytes += linkerBytes.length;
  pyodide.FS.writeFile(`/wheels/${LINKER_WHEEL}`, linkerBytes);
  await pyodide.runPythonAsync(`
import sysconfig, zipfile
from pathlib import Path
site = Path(sysconfig.get_path("purelib"))
site.mkdir(parents=True, exist_ok=True)
for wheel in sorted(Path("/wheels").glob("*.whl")):
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(site)
`);
  return { ms: Math.round(performance.now() - started), bytes };
}

export interface Engine {
  info: EngineInfo;
  run(payload: AppRequestPayload): string;
  write(name: string, bytes: Uint8Array): void;
  /** Read a file the engine wrote, or null when it is not in MEMFS. */
  read(path: string): Uint8Array | null;
  drop(name: string): void;
  /** Remove a prior export file or directory within the worker workspace before retrying. */
  removePath(path: string): void;
  memoryBytes(): number;
  close(): void;
}

export async function boot(vendor = VENDOR): Promise<Engine> {
  const manifest = await readVendored(vendor);
  const started = performance.now();
  const pyodide = await loadRuntime(vendor);
  const initMs = Math.round(performance.now() - started);
  const wheels = await installWheels(pyodide, manifest.wheels, vendor);
  await pyodide.runPythonAsync(SHIM);
  const info = JSON.parse(pyodide.runPython("_info()") as string) as Omit<
    EngineInfo,
    "runtime" | "initMs" | "installMs" | "wheelBytes"
  >;
  return {
    info: {
      ...info,
      runtime: manifest.pyodide,
      initMs,
      installMs: wheels.ms,
      wheelBytes: wheels.bytes,
    },
    run: (payload) => pyodide.runPython(`_handle(${JSON.stringify(JSON.stringify(payload))})`) as string,
    write: (name, bytes) => writeDocument(pyodide, name, bytes),
    read: (path) => {
      try {
        return pyodide.FS.readFile(path) as Uint8Array;
      } catch {
        return null;
      }
    },
    drop: (name) => {
      const path = `/workspace/${name}`;
      try {
        pyodide.FS.unlink(path);
      } catch {
        // A document that is not in MEMFS is already released; nothing to do.
      }
    },
    removePath: (path) => {
      if (!path.startsWith("/workspace/") || path.includes("..")) {
        throw new Error(`refusing to remove path outside the worker workspace: ${path}`);
      }
      pyodide.runPython(`
from pathlib import Path
import shutil
path = Path(${JSON.stringify(path)})
if path.is_dir():
    shutil.rmtree(path)
else:
    path.unlink(missing_ok=True)
`);
    },
    memoryBytes: () =>
      (performance as unknown as { memory?: { usedJSHeapSize: number } }).memory?.usedJSHeapSize ?? 0,
    /**
     * Drops Python-side references.  The WASM heap itself is only released when the worker is
     * terminated, which is what `EngineClient.reset()` does.
     */
    close: () => {
      pyodide.runPython("import gc\ngc.collect()");
    },
  };
}

/** Documents reach MEMFS through `FS.writeFile`; a same-named write replaces the old bytes. */
export function writeDocument(pyodide: PyodideInterface, name: string, bytes: Uint8Array): void {
  pyodide.FS.mkdirTree("/workspace");
  pyodide.FS.writeFile(`/workspace/${name}`, bytes);
}
