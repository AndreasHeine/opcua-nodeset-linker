/** The UI's side of the worker protocol: request, cancel, reset, download. */
import type { AppRequestPayload, AppResult, DocumentInput, ExecutionState, Operation, UiMessage, WorkerMessage } from "./protocol";

export interface RunOutcome {
  state: ExecutionState;
  result?: AppResult;
  error?: string;
  artifacts?: Record<string, Uint8Array>;
  memoryBytes?: number;
}

export class EngineClient {
  private worker: Worker;
  private nextId = 1;
  private pending = new Map<number, (outcome: RunOutcome) => void>();
  /**
   * Called synchronously from the worker's `message` event, before the promise resolves.  Writing the
   * session state here matters: Svelte's async-context tracking carries the reactive context through
   * promises, timers and message ports, so a write made in a promise continuation is rolled back when
   * that context ends and never reaches the DOM.  A browser event task carries no such context.
   */
  private onOutcome: ((outcome: RunOutcome) => void) | null;

  constructor(worker: Worker, onOutcome: ((outcome: RunOutcome) => void) | null = null) {
    this.worker = worker;
    this.onOutcome = onOutcome;
    this.worker.onmessage = (event: MessageEvent<WorkerMessage>) => {
      const message = event.data;
      if (message.type !== "response") return;
      const resolve = this.pending.get(message.id);
      if (resolve === undefined) return;
      this.pending.delete(message.id);
      const outcome: RunOutcome = {
        state: message.state,
        result: message.result,
        error: message.error,
        artifacts: message.artifact_bytes,
        memoryBytes: message.memory_bytes,
      };
      this.onOutcome?.(outcome);
      resolve(outcome);
    };
  }

  /**
   * The engine worker, resolved relative to this module so Vite emits a hashed asset in the
   * production build — a literal `"/src/..."` string would 404 once the app is built.
   */
  static createWorker(): Worker {
    return new Worker(new URL("./worker/engine.worker.ts", import.meta.url), { type: "module" });
  }

  static create(onOutcome: ((outcome: RunOutcome) => void) | null = null): EngineClient {
    return new EngineClient(EngineClient.createWorker(), onOutcome);
  }

  run(operation: Operation, payload: AppRequestPayload, documents: DocumentInput[] = []): Promise<RunOutcome> {
    const id = this.nextId++;
    const message: UiMessage = { type: "request", id, operation, payload, documents };
    return new Promise((resolve) => {
      this.pending.set(id, resolve);
      this.worker.postMessage(message, { transfer: documents.map((document) => document.bytes.buffer) });
    });
  }

  /**
   * Marks a run cancelled: the message goes to the worker and the pending result is discarded,
   * because a WASM stage already in flight cannot be interrupted.
   */
  cancel(id: number): void {
    this.worker.postMessage({ type: "cancel", id } satisfies UiMessage);
    const resolve = this.pending.get(id);
    if (resolve !== undefined) {
      this.pending.delete(id);
      resolve({ state: "cancelled" });
    }
  }

  /** Reset releases everything: the worker is terminated and a fresh one takes its place. */
  reset(factory: () => Worker = EngineClient.createWorker): EngineClient {
    for (const resolve of this.pending.values()) resolve({ state: "cancelled" });
    this.pending.clear();
    this.worker.terminate();
    return new EngineClient(factory(), this.onOutcome);
  }

  /** Download an engine-written file; the object URL is revoked immediately after use. */
  download(name: string, bytes: Uint8Array): void {
    const type = name.toLowerCase().endsWith(".zip") ? "application/zip" : "application/xml";
    const url = URL.createObjectURL(new Blob([bytes.buffer as ArrayBuffer], { type }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = name;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  }
}
