/**
 * The typed worker protocol.  The UI never computes a semantic fact; it sends an operation and
 * renders what the engine answered.
 */

/** Execution state of a run — deliberately separate from the semantic status. */
export type ExecutionState = "idle" | "running" | "completed" | "failed" | "cancelled";

/** The operations `nodeset_linker.app.run_operation` accepts. */
export type Operation =
  | "load"
  | "roots"
  | "reduce"
  | "validate"
  | "explain"
  | "diff"
  | "export"
  | "export_split";

/** The semantic verdict vocabulary the CLI and the engine share. */
export type Status = "PASSED" | "PASSED WITH WARNINGS" | "FAILED" | "REVIEW REQUIRED" | "BLOCKED";

/** One validation or diff finding, exactly as the engine flattened it. */
export interface Finding {
  severity: "breaking" | "advisory" | "info" | "error" | "warning";
  code: string;
  message: string;
  rule_id?: string | null;
  clause?: string | null;
  node_id?: string | null;
  waived?: boolean;
}

/** Artifact descriptor: what the engine wrote, hashed. */
export interface Artifact {
  path: string;
  bytes: number;
  sha256: string;
}

/** The payload `AppResponse.as_json()` produces. */
export interface RootCandidate {
  selector: string;
  browse_name: string;
  node_id: string;
  node_class: string;
  is_namespace_metadata: boolean;
}

export interface AppResult {
  operation: Operation;
  status: Status;
  summary: Record<string, unknown>;
  findings: Finding[];
  artifacts: {
    roots?: string[];
    merged?: Artifact;
    archive?: Artifact;
    manifest?: Artifact;
    files?: Record<string, Artifact>;
    json_sha256?: string;
  };
  next_actions: string[];
  exit_code: number;
}

/** The payload `AppRequest` is built from; keys match the Python field names. */
export interface AppRequestPayload {
  operation: Operation;
  config_text?: string | null;
  nodesets?: string[];
  bundle?: string | null;
  stream?: boolean;
  query?: string | null;
  old?: string | null;
  new?: string | null;
  impact?: boolean;
  waive_rules?: string[];
  accept_breaking?: boolean;
  output?: string | null;
  preview_roots?: boolean;
}

/** A document handed to the worker.  Bytes are transferred, never copied twice. */
export interface DocumentInput {
  name: string;
  bytes: Uint8Array;
}

export interface RequestMessage {
  type: "request";
  id: number;
  operation: Operation;
  payload: AppRequestPayload;
  /** Documents to place in MEMFS before the run; replaces same-named files. */
  documents?: DocumentInput[];
}

export interface ProgressMessage {
  type: "progress";
  id: number;
  state: ExecutionState;
  stage: string;
}

export interface ResponseMessage {
  type: "response";
  id: number;
  state: ExecutionState;
  result?: AppResult;
  error?: string;
  /** Exported file bytes keyed by their engine path, transferred out of the worker. */
  artifact_bytes?: Record<string, Uint8Array>;
  /** Bytes the worker reported after the run, for the memory readout. */
  memory_bytes?: number;
}

export interface CancelMessage {
  type: "cancel";
  id: number;
}

export type WorkerMessage = ProgressMessage | ResponseMessage;
export type UiMessage = RequestMessage | CancelMessage;

/** A file the app reads as bytes, so it can reach MEMFS without any upload path. */
export async function readDocument(file: File): Promise<DocumentInput> {
  const buffer = await file.arrayBuffer();
  return { name: file.name, bytes: new Uint8Array(buffer) };
}
