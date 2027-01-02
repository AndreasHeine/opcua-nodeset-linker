/**
 * Vendor the pinned Pyodide runtime and the wheels the linker needs into
 * `web/public/vendor/`, so the built app never reaches a public PyPI or a CDN at
 * runtime.
 *
 * The pins live in `vendor-manifest.json` (checked in): the runtime files come from
 * the pinned `pyodide` npm package, the wheels from the matching Pyodide release, and
 * every asset carries its SHA-256. Re-running the script verifies the pins rather than
 * trusting whatever is on disk, so a corrupted or swapped asset is refused.
 */
import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const MANIFEST_PATH = join(ROOT, "vendor-manifest.json");
const PYODIDE_PACKAGE = join(ROOT, "node_modules", "pyodide");
/** Runtime files copied out of the pinned npm package. */
const RUNTIME = ["pyodide.js", "pyodide.mjs", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"];
/** Wheels the linker imports at runtime, by the name the pinned lock uses. */
const WHEELS = ["lxml", "pydantic-core", "pydantic", "annotated-types", "typing-extensions", "typing-inspection", "pyyaml", "networkx", "decorator"];

function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

async function read(path) {
  return new Uint8Array(await readFile(path));
}

async function ensure(target, bytes, expected) {
  let existing = null;
  try {
    existing = await readFile(target);
  } catch {
    existing = null;
  }
  if (existing && sha256(existing) === expected) return { path: target, bytes: existing.length, source: "cached" };
  await mkdir(dirname(target), { recursive: true });
  await writeFile(target, bytes);
  return { path: target, bytes: bytes.length, source: "vendored" };
}

async function main() {
  const manifest = JSON.parse(await readFile(MANIFEST_PATH, "utf8"));
  const pkg = JSON.parse(await readFile(join(PYODIDE_PACKAGE, "package.json"), "utf8"));
  const lock = JSON.parse(await readFile(join(PYODIDE_PACKAGE, "pyodide-lock.json"), "utf8"));
  if (manifest.pyodide !== pkg.version || manifest.abi !== lock.info.abi_version) {
    throw new Error(`node_modules/pyodide is ${pkg.version} / abi ${lock.info.abi_version}; manifest pins ${manifest.pyodide} / ${manifest.abi}`);
  }
  const base = manifest.cdn.replace(/\/$/, "");
  const rows = [];

  for (const asset of manifest.assets) {
    const target = join(ROOT, "public", "vendor", asset.path);
    let bytes;
    if (asset.source === "npm") {
      const fromPackage = await read(join(PYODIDE_PACKAGE, asset.path));
      if (sha256(fromPackage) !== asset.sha256) {
        throw new Error(`${asset.path}: the installed pyodide package no longer matches the manifest pin`);
      }
      bytes = fromPackage;
    } else {
      const response = await fetch(`${base}/${asset.url}`);
      if (!response.ok) throw new Error(`${asset.url}: HTTP ${response.status}`);
      bytes = new Uint8Array(await response.arrayBuffer());
      if (sha256(bytes) !== asset.sha256) throw new Error(`${asset.url}: sha256 ${sha256(bytes)}, manifest pins ${asset.sha256}`);
    }
    rows.push(await ensure(target, bytes, asset.sha256));
  }

  const wheelNames = WHEELS.map((name) => lock.packages[name]?.file_name ?? null);
  const missing = wheelNames.filter((name) => name === null);
  if (missing.length) throw new Error(`the pinned lock file has no wheel for: ${missing.join(", ")}`);

  const report = {
    pyodide: manifest.pyodide,
    python: lock.info.python,
    abi: manifest.abi,
    wheels: wheelNames,
    assets: rows.map((row) => ({ path: row.path.replace(/\\/g, "/"), bytes: row.bytes, source: row.source })),
  };
  await writeFile(join(ROOT, "public", "vendor", "vendored.json"), `${JSON.stringify(report, null, 2)}\n`);
  for (const row of rows) console.log(`${row.source} ${String(row.bytes).padStart(9)} ${row.path.replace(/\\/g, "/")}`);
  console.log(`total ${rows.reduce((sum, row) => sum + row.bytes, 0)} bytes; wheels required at runtime: ${wheelNames.join(", ")}`);
}

main().catch((error) => {
  console.error(error.message);
  process.exit(1);
});
