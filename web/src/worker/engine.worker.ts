/// <reference lib="webworker" />
import type { AppResult, CancelMessage, RequestMessage, WorkerMessage } from "../protocol";
import { boot, type Engine } from "./engine";

/**
 * The engine worker.  It owns exactly one Pyodide instance; resetting the workspace terminates the
 * worker, which is the only real cancellation the WASM build supports.  Cancellation between
 * stages discards the result rather than pretending to interrupt a running stage.
 */
let engine: Engine | null = null;
let cancelled = 0;

async function ensure(): Promise<Engine> {
  if (engine === null) engine = await boot();
  return engine;
}

function send(message: WorkerMessage, transfer: Uint8Array[] = []): void {
  self.postMessage(message, { transfer: transfer.map((bytes) => bytes.buffer) });
}

/** The exported file bytes, so the UI can offer a download without re-serialising anything. */
function artifactPayload(current: Engine, result: AppResult): { bytes: Record<string, Uint8Array>; transfer: Uint8Array[] } {
  const bytes: Record<string, Uint8Array> = {};
  const transfer: Uint8Array[] = [];
  const paths: string[] = [];
  if (result.operation === "export_split" && result.artifacts.archive) {
    // The browser downloads split output as one archive containing every model file and manifest.
    paths.push(result.artifacts.archive.path);
  } else {
    if (result.artifacts.merged) paths.push(result.artifacts.merged.path);
    for (const entry of Object.values(result.artifacts.files ?? {})) paths.push(entry.path);
    if (result.artifacts.manifest) paths.push(result.artifacts.manifest.path);
  }
  for (const path of paths) {
    const data = current.read(path);
    if (data !== null) {
      bytes[path] = data;
      transfer.push(data);
    }
  }
  return { bytes, transfer };
}

self.onmessage = async (event: MessageEvent<RequestMessage | CancelMessage>) => {
  const message = event.data;
  if (message.type === "cancel") {
    cancelled = message.id;
    send({ type: "response", id: message.id, state: "cancelled" });
    return;
  }

  const id = message.id;
  send({ type: "progress", id, state: "running", stage: "boot" });
  try {
    const current = await ensure();
    if (cancelled === id) return;
    for (const document of message.documents ?? []) {
      current.write(document.name, document.bytes);
    }
    if (
      message.operation === "export_split" &&
      message.payload.output !== undefined &&
      message.payload.output !== null
    ) {
      // MEMFS persists across runs in this worker, unlike a fresh CLI output directory. Clear the
      // app-owned bundle and its ZIP before retrying so a previous export cannot make a new run fail.
      current.removePath(message.payload.output);
      current.removePath(`${message.payload.output}.zip`);
    }
    send({ type: "progress", id, state: "running", stage: message.operation });
    const result = JSON.parse(current.run(message.payload)) as AppResult;
    if (cancelled === id) {
      send({ type: "response", id, state: "cancelled" });
      return;
    }
    const { bytes, transfer } = artifactPayload(current, result);
    send({ type: "response", id, state: "completed", result, artifact_bytes: bytes, memory_bytes: current.memoryBytes() }, transfer);
  } catch (error) {
    send({
      type: "response",
      id,
      state: "failed",
      error: error instanceof Error ? error.message : String(error),
    });
  }
};
