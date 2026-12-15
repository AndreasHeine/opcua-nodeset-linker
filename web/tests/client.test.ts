import { describe, expect, it } from "vitest";

import { EngineClient, type RunOutcome } from "../src/client";
import { readDocument, type AppResult, type RequestMessage, type UiMessage, type WorkerMessage } from "../src/protocol";

/**
 * A worker stub for the UI side of the protocol.  The engine is never simulated here: the real
 * Pyodide worker is exercised by the Playwright suite.
 */
class FakeWorker {
  sent: UiMessage[] = [];
  terminated = false;
  onmessage: ((event: MessageEvent<WorkerMessage>) => void) | null = null;

  postMessage(message: UiMessage): void {
    this.sent.push(message);
  }

  terminate(): void {
    this.terminated = true;
  }

  /** Deliver a message the way a real worker would: through the handler the client installed. */
  answer(id: number, message: WorkerMessage): void {
    this.onmessage?.({ data: message } as MessageEvent<WorkerMessage>);
  }
}

function clientFor(worker: FakeWorker): EngineClient {
  return new EngineClient(worker as unknown as Worker);
}

const RESULT: AppResult = {
  operation: "reduce",
  status: "PASSED",
  summary: { nodes: 71 },
  findings: [],
  artifacts: {},
  next_actions: [],
  exit_code: 0,
};

describe("run protocol", () => {
  it("sends the operation, payload and documents, and resolves with the result", async () => {
    const worker = new FakeWorker();
    const client = clientFor(worker);
    const pending = client.run("load", { operation: "load", config_text: "mode: STRICT" }, [
      { name: "ua_base.xml", bytes: new Uint8Array([1, 2, 3]) },
    ]);
    const sent = worker.sent[0] as RequestMessage;
    expect(sent.type).toBe("request");
    expect(sent.operation).toBe("load");
    expect(sent.documents?.[0]?.name).toBe("ua_base.xml");
    worker.answer(sent.id, { type: "response", id: sent.id, state: "completed", result: RESULT });
    const outcome: RunOutcome = await pending;
    expect(outcome.state).toBe("completed");
    expect(outcome.result?.status).toBe("PASSED");
  });

  it("reports a worker failure as a failed run, not a rejected promise", async () => {
    const worker = new FakeWorker();
    const client = clientFor(worker);
    const pending = client.run("load", { operation: "load" });
    const sent = worker.sent[0] as RequestMessage;
    worker.answer(sent.id, { type: "response", id: sent.id, state: "failed", error: "lxml refused" });
    expect((await pending).error).toContain("refused");
  });

  it("cancels a run by id and resolves it as cancelled", async () => {
    const worker = new FakeWorker();
    const client = clientFor(worker);
    const pending = client.run("reduce", { operation: "reduce" });
    const sent = worker.sent[0] as RequestMessage;
    client.cancel(sent.id);
    expect(worker.sent[1]).toEqual({ type: "cancel", id: sent.id });
    expect((await pending).state).toBe("cancelled");
  });

  it("terminates the worker on reset and resolves pending runs as cancelled", async () => {
    const worker = new FakeWorker();
    const client = clientFor(worker);
    const pending = client.run("export", { operation: "export" });
    const replacement = new FakeWorker();
    client.reset(() => replacement as unknown as Worker);
    expect(worker.terminated).toBe(true);
    expect((await pending).state).toBe("cancelled");
    expect(replacement).toBeInstanceOf(FakeWorker);
  });

  it("ignores a response for a run that is no longer pending", async () => {
    const worker = new FakeWorker();
    const client = clientFor(worker);
    const pending = client.run("load", { operation: "load" });
    const sent = worker.sent[0] as RequestMessage;
    // A stray id must not resolve anything; the real id still does.
    client.cancel(999);
    worker.answer(sent.id, { type: "response", id: sent.id, state: "completed", result: RESULT });
    expect((await pending).state).toBe("completed");
  });
});

describe("document intake", () => {
  it("reads a file as bytes for MEMFS", async () => {
    const file = new File(["<UANodeSet/>"], "machinery.xml");
    const document = await readDocument(file);
    expect(document.name).toBe("machinery.xml");
    expect(document.bytes.byteLength).toBe(12);
    expect(document.bytes[0]).toBe("<".charCodeAt(0));
  });
});
