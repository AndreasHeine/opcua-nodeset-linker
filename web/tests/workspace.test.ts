import { describe, expect, it } from "vitest";

import type { AppResult, DocumentInput, Operation } from "../src/protocol";
import {
  canRun,
  gate,
  heldBytes,
  initialWorkspace,
  invalidate,
  isFresh,
  isStale,
  page,
  record,
  removeDocument,
  replaceDocuments,
  setConfig,
  statistics,
} from "../src/state/workspace";

const DEFAULT_CONFIG =
  "mode: STRICT\nroots:\n  - browseName=MSSControllerType\nexternal:\n  - http://opcfoundation.org/UA/\n";

function doc(name: string, size: number): DocumentInput {
  return { name, bytes: new Uint8Array(size) };
}

function result(operation: Operation, status: AppResult["status"] = "PASSED"): AppResult {
  return {
    operation,
    status,
    summary: { nodes: 71, root_count: 1, original_nodes: 71, retained_nodes: 19, removed_nodes: 52 },
    findings: [],
    artifacts: {},
    next_actions: [],
    exit_code: 0,
  };
}

function workspaceWithResults(operations: Operation[]) {
  let state = initialWorkspace(DEFAULT_CONFIG);
  state = replaceDocuments(state, [doc("ua_base.xml", 1024), doc("machinery.xml", 2048)]);
  for (const operation of operations) state = record(state, result(operation));
  return state;
}

describe("documents", () => {
  it("replaces instead of appending", () => {
    let state = replaceDocuments(initialWorkspace(DEFAULT_CONFIG), [doc("a.xml", 10)]);
    state = replaceDocuments(state, [doc("b.xml", 20)]);
    expect(state.documents.map((document) => document.name)).toEqual(["b.xml"]);
    expect(heldBytes(state)).toBe(20);
  });

  it("releases bytes when a document is removed", () => {
    let state = replaceDocuments(initialWorkspace(DEFAULT_CONFIG), [doc("a.xml", 10), doc("b.xml", 30)]);
    expect(heldBytes(state)).toBe(40);
    state = removeDocument(state, "a.xml");
    expect(heldBytes(state)).toBe(30);
  });
});

describe("invalidation", () => {
  it("marks every dependent result stale when documents change", () => {
    let state = workspaceWithResults(["load", "roots", "reduce", "validate", "export"]);
    // Only the operations that actually ran are fresh; the ones never run stay stale.
    expect(state.stale).toEqual(["explain", "export_split"]);
    state = replaceDocuments(state, [doc("machinery.xml", 2048)]);
    for (const operation of ["load", "roots", "reduce", "validate", "export", "export_split"] as const) {
      expect(state.stale).toContain(operation);
    }
  });

  it("keeps document loading fresh when only the retention policy changes", () => {
    let state = workspaceWithResults(["load", "roots", "reduce"]);
    state = setConfig(state, "mode: RUNTIME\nroots:\n  - browseName=MSSControllerType\n");
    expect(isFresh(state, "load")).toBe(true);
    expect(state.stale).toContain("roots");
    expect(state.stale).toContain("reduce");
  });

  it("also invalidates the comparison when the configuration changes", () => {
    let state = workspaceWithResults(["load", "roots", "reduce", "diff"]);
    state = setConfig(state, "mode: RUNTIME\nroots:\n  - browseName=MSSControllerType\n");
    expect(state.stale).toContain("diff");
    expect(isFresh(state, "load")).toBe(true);
    expect(state.exportStatus).toBeNull();
  });

  it("clears staleness only for the operation that ran again", () => {
    let state = workspaceWithResults(["roots", "reduce"]);
    state = invalidate(state, "config");
    state = record(state, result("reduce"));
    expect(state.stale).not.toContain("reduce");
    expect(state.stale).toContain("roots");
  });

  it("keeps the config refusal so step 3 can name the YAML spelling", () => {
    for (const kind of ["config", "parse"]) {
      const state = record(initialWorkspace(DEFAULT_CONFIG), {
        ...result("reduce", "FAILED"),
        summary: { kind },
        findings: [{ severity: "error", code: "CONFIG", message: "unknown key 'no_such_key'" }],
      });
      expect(state.configError).toContain("no_such_key");
      expect(isFresh(state, "reduce")).toBe(false);
    }
  });
});

describe("gates", () => {
  it("blocks everything before a document exists", () => {
    const state = initialWorkspace(DEFAULT_CONFIG);
    for (const step of [1, 2, 3, 4, 5, 6, 7, 8] as const) {
      expect(gate(state, step)).toBe("needs-documents");
    }
    expect(canRun(state, "export")).toBe(false);
  });

  it("lets step 2 run as soon as a document exists", () => {
    const state = replaceDocuments(initialWorkspace(DEFAULT_CONFIG), [doc("machinery.xml", 2048)]);
    expect(gate(state, 2)).toBe("ok");
    expect(gate(state, 3)).toBe("ok");
    expect(canRun(state, "roots")).toBe(true);
  });

  it("marks a stale root result but never blocks the step that produced it", () => {
    let state = workspaceWithResults(["roots"]);
    expect(gate(state, 2)).toBe("ok");
    state = invalidate(state, "documents");
    expect(isStale(state, "roots")).toBe(true);
    expect(canRun(state, "roots")).toBe(true);
  });

  it("lets the analysis step run again after it refused the config", () => {
    let state = workspaceWithResults(["roots"]);
    state = record(state, { ...result("reduce", "FAILED"), summary: { kind: "config" } });
    expect(gate(state, 3)).toBe("ok");
    expect(canRun(state, "reduce")).toBe(true);
    expect(gate(state, 4)).toBe("needs-analysis");
  });

  it("requires a passed analysis before export", () => {
    let state = workspaceWithResults(["roots"]);
    expect(gate(state, 8)).toBe("needs-analysis");
    state = record(state, result("reduce", "FAILED"));
    expect(gate(state, 8)).toBe("needs-analysis");
    expect(canRun(state, "export")).toBe(false);
    state = record(state, result("reduce"));
    expect(gate(state, 8)).toBe("ok");
    expect(canRun(state, "export")).toBe(true);
  });

  it("keeps the optional compare step gated on two documents", () => {
    let state = replaceDocuments(initialWorkspace(DEFAULT_CONFIG), [doc("machinery.xml", 2048)]);
    state = record(state, result("roots"));
    state = record(state, result("reduce"));
    expect(gate(state, 6)).toBe("needs-compare");
    state = replaceDocuments(state, [doc("old.xml", 10), doc("new.xml", 10)]);
    state = record(state, result("roots"));
    state = record(state, result("reduce"));
    expect(gate(state, 6)).toBe("ok");
    expect(gate(state, 8)).toBe("ok");
  });
});

describe("analysis view", () => {
  it("reads numeric statistics only", () => {
    const state = workspaceWithResults(["reduce"]);
    expect(statistics(state)).toEqual({
      nodes: 71,
      root_count: 1,
      original_nodes: 71,
      retained_nodes: 19,
      removed_nodes: 52,
    });
  });

  it("pages findings and clamps the index", () => {
    const findings = Array.from({ length: 60 }, (_, index) => index);
    expect(page(findings, 1, 25).shown).toHaveLength(25);
    expect(page(findings, 3, 25).shown).toHaveLength(10);
    expect(page(findings, 99, 25).pages).toBe(3);
    expect(page([], 5, 25).pages).toBe(1);
  });
});
