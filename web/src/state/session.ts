/**
 * The wizard's runtime state: documents, policy, run state, results, export artifacts.
 *
 * State changes happen in one place — `applyOutcome`, called synchronously from the engine worker's
 * `message` event — rather than in a promise continuation or the component.  Svelte 5 carries the
 * reactive context through `await`, timers and message ports and rolls back mutations made after that
 * context resumes, so a workspace write made where a run's reply is awaited never reaches the DOM.  A
 * browser event task carries no such context, so the write there sticks (verified against a built app;
 * see docs/web-ui.md §6).
 */
import { flushSync } from "svelte";
import { get, writable, type Readable, type Writable } from "svelte/store";

import { EngineClient, type RunOutcome } from "../client";
import {
  readDocument,
  type AppRequestPayload,
  type DocumentInput,
  type Operation,
  type RootCandidate,
} from "../protocol";
import {
  initialWorkspace,
  record,
  removeDocument,
  replaceDocuments,
  setConfig,
  type HeldDocument,
  type WorkspaceState,
} from "./workspace";

/** The showcase example root; the root picker replaces/adds roots for other models. */
export const DEFAULT_POLICY =
  "mode: STRICT\nroots:\n  - nodeId=nsu=http://umati.org/UA/ShowCaseMachineTool/;i=5003\nexternal:\n  - http://opcfoundation.org/UA/\nvalidate_before_export: true\n";

export interface CompareSides {
  old: string;
  new: string;
}

export interface SessionState {
  workspace: WorkspaceState;
  /** The operation currently running, or `null` when the session is idle. */
  running: Operation | null;
  /** Peak worker memory reported by the last run that measured it. */
  memoryBytes: number;
  compareSides: CompareSides;
  rootCandidates: RootCandidate[];
  rootSearchError: string | null;
  rootSearchQuery: string;
}

const store: Writable<SessionState> = writable({
  workspace: initialWorkspace(DEFAULT_POLICY),
  running: null,
  memoryBytes: 0,
  compareSides: { old: "", new: "" },
  rootCandidates: [],
  rootSearchError: null,
  rootSearchQuery: "",
});

export const session: Readable<SessionState> = { subscribe: store.subscribe };

let client: EngineClient | null = null;
/** The operation whose reply is being awaited, so the worker's message task knows what it produced. */
let pendingOperation: Operation | null = null;
/** Documents that were sent with the pending request; a run that reads them records them. */
let pendingDocuments: HeldDocument[] | null = null;
/** Compare paths chosen for the pending diff, recorded when its reply arrives. */
let pendingCompare: CompareSides | null = null;
let pendingRootSearch = false;
let pendingRootQuery = "";

/** Reads the simple top-level selector list used by LinkerConfig, preserving selector text. */
function rootSelectorsFromPolicy(policy: string): string[] {
  const lines = policy.split(/\r\n|\n|\r/);
  const index = lines.findIndex((line) => /^roots\s*:/.test(line));
  if (index === -1) return [];
  const header = lines[index] ?? "";
  const inline = header.slice(header.indexOf(":") + 1).trim();
  if (inline.startsWith("[") && inline.endsWith("]")) {
    return inline
      .slice(1, -1)
      .split(",")
      .map((selector) => selector.trim().replace(/^(["'])(.*)\1$/, "$2"))
      .filter(Boolean);
  }
  const selectors: string[] = [];
  for (let cursor = index + 1; cursor < lines.length; cursor += 1) {
    const line = lines[cursor] ?? "";
    if (line !== "" && !/^[ \t]/.test(line)) break;
    const match = line.match(/^\s+-\s*(.*?)\s*$/);
    if (match?.[1]) selectors.push(match[1].replace(/^(["'])(.*)\1$/, "$2"));
  }
  return selectors;
}

/** Replaces only the top-level YAML roots list, preserving every other policy field. */
function withRootSelectors(policy: string, selectors: string[]): string {
  const lines = policy.split(/\r\n|\n|\r/);
  const rootIndex = lines.findIndex((line) => /^roots\s*:/.test(line));
  const section = ["roots:", ...selectors.map((selector) => `  - ${selector}`)];
  if (rootIndex === -1) return `${policy.trimEnd()}\n${section.join("\n")}\n`;

  let end = rootIndex + 1;
  while (end < lines.length && (lines[end] === "" || /^[ \t]/.test(lines[end] ?? ""))) end += 1;
  lines.splice(rootIndex, end - rootIndex, ...section);
  return `${lines.join("\n").replace(/\n+$/, "")}\n`;
}

/** Composes the config the engine validates: the edited policy plus the documents in the request. */
function configText(state: SessionState, documents: HeldDocument[]): string {
  const nodesets = documents.map((document) => `  - /workspace/${document.name}`).join("\n");
  return `nodesets:\n${nodesets}\n${state.workspace.configText}`;
}

function payloadFor(
  state: SessionState,
  operation: Operation,
  extra: Partial<AppRequestPayload>,
  waiveRules: string[],
  documents: HeldDocument[],
  compareSides: CompareSides
): AppRequestPayload {
  const payload: AppRequestPayload = {
    operation,
    config_text: operation === "diff" ? null : configText(state, documents),
    nodesets: documents.map((document) => `/workspace/${document.name}`),
    stream: true,
    preview_roots: operation === "roots",
    ...extra,
  };
  if (operation === "export") payload.output = "/workspace/reduced.xml";
  if (operation === "export_split") payload.output = "/workspace/bundle";
  if (operation === "diff") {
    payload.old = compareSides.old;
    payload.new = compareSides.new;
    payload.waive_rules = waiveRules;
    payload.nodesets = [];
  }
  return payload;
}

/** Records a run that never produced an engine response (cancelled, or the worker itself failed). */
function failure(state: SessionState, operation: Operation, kind: string, message: string): SessionState {
  return {
    ...state,
    running: null,
    workspace: record(state.workspace, {
      operation,
      status: "FAILED",
      summary: { kind, message },
      findings: [],
      artifacts: {},
      next_actions: [],
      exit_code: 1,
    }),
  };
}

/**
 * Writes the result of a finished run.  Runs in the worker's `message` event handler, where no
 * reactive context is active — the only place a write reliably reaches the DOM.
 */
function applyOutcome(operation: Operation, outcome: RunOutcome): void {
  const current = get(store);
  if (pendingRootSearch) {
    const matches = outcome.result?.summary.matches;
    const rootCandidates = Array.isArray(matches) ? (matches as RootCandidate[]) : [];
    const failureMessage =
      outcome.state !== "completed"
        ? outcome.error ?? ""
        : outcome.result?.status === "FAILED"
          ? outcome.result.findings[0]?.message ?? ""
          : null;
    const newerQuery = current.rootSearchQuery !== pendingRootQuery ? current.rootSearchQuery : null;
    pendingRootSearch = false;
    pendingRootQuery = "";
    pendingOperation = null;
    store.set({
      ...current,
      running: null,
      rootCandidates: failureMessage === null ? rootCandidates : [],
      rootSearchError: failureMessage,
    });
    flushSync();
    if (newerQuery !== null) searchRootCandidates(newerQuery);
    return;
  }
  let next: SessionState;
  if (outcome.state !== "completed" || outcome.result === undefined) {
    next = failure(
      current,
      operation,
      outcome.state === "cancelled" ? "cancelled" : "engine",
      outcome.error ?? ""
    );
  } else {
    let workspace = current.workspace;
    // Documents first, then the result: recording first and replacing second would re-invalidate the
    // run that just produced the result.
    if (pendingDocuments !== null) workspace = replaceDocuments(workspace, pendingDocuments);
    workspace = record(workspace, outcome.result);
    next = {
      ...current,
      running: null,
      memoryBytes: outcome.memoryBytes ?? current.memoryBytes,
      workspace,
      compareSides: pendingCompare ?? current.compareSides,
    };
  }
  pendingDocuments = null;
  pendingCompare = null;
  pendingOperation = null;
  store.set(next);
  // `store.set()` invalidates the component, but the worker's `message` event is not one of the
  // DOM events Svelte instruments to flush synchronously, so nothing schedules the update without
  // this call — the DOM would otherwise only catch up on the next unrelated click or input.
  flushSync();
  if (outcome.state === "completed" && outcome.artifacts !== undefined) {
    for (const [path, bytes] of Object.entries(outcome.artifacts)) {
      client?.download(path.split("/").pop() ?? path, bytes);
    }
  }
}

/**
 * Creates the engine worker.  Must be called from module scope before the app mounts: the worker's
 * message listener is where results are applied, and registering it inside a component would bind it
 * to that component's reactive context.
 */
export function boot(): void {
  client ??= EngineClient.create((outcome) => {
    if (pendingOperation !== null) applyOutcome(pendingOperation, outcome);
  });
}

/** Runs one operation, with the documents the engine should read. */
function startRun(operation: Operation, extra: Partial<AppRequestPayload>, waiveRules: string[]): void {
  if (client === null || get(store).running !== null) return;
  const state = get(store);
  store.set({ ...state, running: operation });
  const held = pendingDocuments ?? state.workspace.documents;
  const compareSides = pendingCompare ?? state.compareSides;
  // Copies are transferred into the worker; the workspace keeps the originals, so a second run of
  // the same document still has its bytes.
  const documents: DocumentInput[] = held.map((document) => ({
    name: document.name,
    bytes: document.bytes.slice(),
  }));
  pendingOperation = operation;
  client.run(operation, payloadFor(state, operation, extra, waiveRules, held, compareSides), documents);
}

/**
 * Runs one operation with the documents already held by the workspace.  The click handler only asks
 * for it; the reply is applied by the worker's message task.
 */
export function run(
  operation: Operation,
  extra: Partial<AppRequestPayload> = {},
  waiveRules: string[] = []
): void {
  pendingDocuments = null;
  pendingCompare = null;
  pendingRootSearch = false;
  pendingRootQuery = "";
  startRun(operation, extra, waiveRules);
}

/**
 * Searches BrowseNames through the Python root resolver, using its glob matcher and preview output.
 * Search requests are preview-only: they do not overwrite the actual configured roots result.
 */
export function searchRootCandidates(query: string): void {
  const trimmed = query.trim();
  const state = get(store);
  store.set({ ...state, rootSearchQuery: trimmed, rootCandidates: [], rootSearchError: null });
  flushSync();
  if (trimmed.length < 2) return;
  if (state.workspace.documents.length === 0 || state.running !== null || client === null) return;

  const held = state.workspace.documents;
  const selector = /^(?:nsu=|ns=|i=|s=|g=|b=)/i.test(trimmed)
    ? trimmed
    : `browseName=*${trimmed}*`;
  const searchPolicy = withRootSelectors(state.workspace.configText, [selector]);
  const searchState: SessionState = {
    ...state,
    workspace: { ...state.workspace, configText: searchPolicy },
  };
  pendingDocuments = null;
  pendingCompare = null;
  pendingRootSearch = true;
  pendingRootQuery = trimmed;
  startRun(
    "roots",
    { config_text: configText(searchState, held), preview_roots: true },
    []
  );
}

/** Selects exactly one engine-returned node, replacing the policy's root list with its stable id. */
export function selectRoot(nodeId: string): void {
  const state = get(store);
  const policy = withRootSelectors(state.workspace.configText, [`nodeId=${nodeId}`]);
  pendingRootSearch = false;
  pendingRootQuery = "";
  store.set({
    ...state,
    workspace: setConfig(state.workspace, policy),
    rootCandidates: [],
    rootSearchError: null,
    rootSearchQuery: "",
  });
}

/** Adds a selected node to the current resolved roots, preserving the existing root set. */
export function addRoot(nodeId: string): void {
  const state = get(store);
  const resolved = state.workspace.results.roots?.summary.roots;
  const resolvedRoots = Array.isArray(resolved)
    ? resolved.filter((value): value is string => typeof value === "string")
    : null;
  const existing =
    resolvedRoots !== null && !state.workspace.stale.includes("roots")
      ? resolvedRoots.map((root) => `nodeId=${root}`)
      : rootSelectorsFromPolicy(state.workspace.configText);
  const selectors = [...new Set([...existing, `nodeId=${nodeId}`])];
  const policy = withRootSelectors(state.workspace.configText, selectors);
  store.set({ ...state, workspace: setConfig(state.workspace, policy), rootSearchError: null });
}

/**
 * Replaces the workspace's documents with `files` — never appending — and loads them.  The bytes are
 * handed to the engine in the request and recorded when its reply arrives, so the document list is
 * written from the worker's message task, not from this async continuation.
 */
export async function importFiles(files: File[]): Promise<void> {
  const documents = (await Promise.all(files.map(readDocument))).map((input) => ({
    name: input.name,
    bytes: input.bytes,
  }));
  pendingDocuments = documents;
  pendingCompare = null;
  startRun("load", {}, []);
}

/** Adds one document for the comparison and runs the diff. */
export async function importCompareFile(file: File, side: "old" | "new"): Promise<void> {
  const document = await readDocument(file);
  const state = get(store);
  pendingDocuments = [...state.workspace.documents, { name: document.name, bytes: document.bytes }];
  pendingCompare = { ...state.compareSides, [side]: `/workspace/${document.name}` };
  startRun("diff", {}, []);
}

export function removeFile(name: string): void {
  const state = get(store);
  store.set({ ...state, workspace: removeDocument(state.workspace, name) });
}

/** Commits an edited policy; the engine, not the client, decides whether it is valid. */
export function commitPolicy(text: string): void {
  const state = get(store);
  if (text === state.workspace.configText) return;
  store.set({ ...state, workspace: setConfig(state.workspace, text) });
}

/** Clears every result and releases the worker, keeping the policy the user wrote. */
export function reset(): void {
  pendingOperation = null;
  pendingDocuments = null;
  pendingCompare = null;
  client = client?.reset() ?? null;
  store.set({
    workspace: initialWorkspace(get(store).workspace.configText),
    running: null,
    memoryBytes: 0,
    compareSides: { old: "", new: "" },
    rootCandidates: [],
    rootSearchError: null,
    rootSearchQuery: "",
  });
}
