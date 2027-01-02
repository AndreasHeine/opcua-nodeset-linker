import type { AppResult, DocumentInput, Operation, Status } from "../protocol";

/** The eight wizard steps. 6 and 7 are optional; the rest gate progress. */
export const STEPS = [
  { id: 1, operation: "load", optional: false },
  { id: 2, operation: "roots", optional: false },
  { id: 3, operation: "reduce", optional: false },
  { id: 4, operation: "validate", optional: false },
  { id: 5, operation: "explain", optional: false },
  { id: 6, operation: "diff", optional: true },
  { id: 7, operation: "export_split", optional: true },
  { id: 8, operation: "export", optional: false },
] as const;

export type StepId = (typeof STEPS)[number]["id"];

/** One document held by the workspace.  Replacing it releases the previous bytes. */
export interface HeldDocument {
  name: string;
  bytes: Uint8Array;
  /** A schema refusal recorded by the engine for this document. */
  refused?: string;
}

/** What the wizard knows and what it must run again. */
export interface WorkspaceState {
  documents: HeldDocument[];
  configText: string;
  /** Set when a run refused the config, so step 3 can name the YAML spelling. */
  configError: string | null;
  results: Partial<Record<Operation, AppResult>>;
  /** Operations whose inputs changed after their result was produced. */
  stale: Operation[];
  exportStatus: Status | null;
}

export function initialWorkspace(configText: string): WorkspaceState {
  return {
    documents: [],
    configText,
    configError: null,
    results: {},
    stale: [],
    exportStatus: null,
  };
}

/** Total bytes the workspace holds — the memory readout's document component. */
export function heldBytes(state: WorkspaceState): number {
  return state.documents.reduce((total, document) => total + document.bytes.byteLength, 0);
}

/**
 * Replace the document set, never append: the previous copies become unreachable, which is the
 * only way a 100k-node fixture does not accumulate in the page's heap across import attempts.
 */
export function replaceDocuments(state: WorkspaceState, inputs: DocumentInput[]): WorkspaceState {
  const documents = inputs.map((input) => ({ name: input.name, bytes: input.bytes }));
  return invalidate({ ...state, documents }, "documents");
}

export function removeDocument(state: WorkspaceState, name: string): WorkspaceState {
  return invalidate(
    { ...state, documents: state.documents.filter((document) => document.name !== name) },
    "documents"
  );
}

export function setConfig(state: WorkspaceState, configText: string): WorkspaceState {
  return invalidate({ ...state, configText, configError: null }, "config");
}

/** Operations a document change invalidates; loading itself does not depend on configuration. */
const DOWNSTREAM: Operation[] = ["load", "roots", "reduce", "validate", "explain", "export", "export_split"];

/**
 * Which results a change invalidates. Replacing documents invalidates the parse and every later
 * operation. A policy edit leaves the loaded semantic model intact, but invalidates root resolution,
 * analysis, explanations and artifacts; comparison results also depend on policy waivers.
 */
export function invalidate(state: WorkspaceState, change: "documents" | "config"): WorkspaceState {
  const stale = new Set<Operation>(state.stale);
  const affected = change === "documents" ? DOWNSTREAM : DOWNSTREAM.filter((operation) => operation !== "load");
  for (const operation of affected) stale.add(operation);
  if (change === "config") stale.add("diff");
  return { ...state, stale: [...stale], exportStatus: null };
}

export function record(state: WorkspaceState, result: AppResult): WorkspaceState {
  const stale = state.stale.filter((operation) => operation !== result.operation);
  // A refused config arrives as a `config` or `parse` failure; step 3 must show the YAML spelling.
  const kind = String(result.summary["kind"] ?? "");
  const configRefused =
    result.status === "FAILED" && (kind === "config" || kind === "parse")
      ? (result.findings[0]?.message ?? "configuration refused")
      : null;
  return {
    ...state,
    results: { ...state.results, [result.operation]: result },
    stale,
    configError: configRefused ?? state.configError,
    exportStatus: result.operation === "export" ? result.status : state.exportStatus,
  };
}

/** A result is fresh only when it ran *and* passed; a refusal is not "done". */
export function isFresh(state: WorkspaceState, operation: Operation): boolean {
  const result = state.results[operation];
  return result !== undefined && result.status !== "FAILED" && !isStale(state, operation);
}

export function isStale(state: WorkspaceState, operation: Operation): boolean {
  return state.stale.includes(operation);
}

/**
 * The prerequisite gate for one step.  A step never gates on its *own* result — that would make
 * the step impossible to run for the first time — only on what upstream must have produced.
 */
export type Gate = "ok" | "needs-documents" | "needs-analysis" | "needs-compare";

export function gate(state: WorkspaceState, step: StepId): Gate {
  if (state.documents.length === 0) return "needs-documents";
  if (step === 6 && state.documents.length < 2) return "needs-compare";
  // Steps 1-3 gather documents, roots and the policy; the analysis (step 3, operation `reduce`) is
  // what steps 4, 5, 7 and 8 depend on.  A step never gates on its own result — step 3 would then
  // never be able to run for the first time.
  if (step === 4 || step === 5 || step === 7 || step === 8) {
    const reduce = state.results.reduce;
    if (reduce === undefined || isStale(state, "reduce")) return "needs-analysis";
    if (reduce.status === "FAILED") return "needs-analysis";
  }
  return "ok";
}

export function canRun(state: WorkspaceState, operation: Operation): boolean {
  const step = STEPS.find((entry) => entry.operation === operation);
  if (step === undefined) return false;
  return gate(state, step.id) === "ok";
}

/** Statistics from a reduce result, for the analysis screen. */
export function statistics(state: WorkspaceState): Record<string, number> {
  const summary = state.results.reduce?.summary ?? {};
  const counts: Record<string, number> = {};
  for (const [key, value] of Object.entries(summary)) {
    if (typeof value === "number") counts[key] = value;
  }
  return counts;
}

/** Paginated view of findings — a 100k-node model can carry thousands of them. */
export function page<T>(items: T[], index: number, size: number): { shown: T[]; pages: number } {
  const pages = Math.max(1, Math.ceil(items.length / size));
  const clamped = Math.min(Math.max(index, 1), pages);
  return { shown: items.slice((clamped - 1) * size, clamped * size), pages };
}
