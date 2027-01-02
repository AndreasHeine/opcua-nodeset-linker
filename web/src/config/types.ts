/**
 * The TypeScript mirror of `schema.json`, which `scripts/emit_config_schema.py` generates from
 * `LinkerConfig`.  Types here describe the *shape* only — validation stays in Python, so a value
 * this file accepts but the engine refuses is reported by the engine, never silently repaired.
 */

export type Mode = "STRICT" | "OPTIONAL_AWARE" | "RUNTIME" | "CUSTOM";
export type ExportMode = "merged" | "split";

export interface CustomRules {
  retain?: string[];
  exclude?: string[];
}

export interface ExportSection {
  mode?: ExportMode;
  file?: string | null;
  directory?: string | null;
}

/** `LinkerConfig` as YAML/JSON text — keys must match the schema exactly (`extra="forbid"`). */
export interface LinkerConfigText {
  nodesets: string[];
  roots: string[];
  mode: Mode;
  external: string[];
  output?: string | null;
  export?: ExportSection | null;
  custom?: CustomRules | null;
  validate_before_export: boolean;
  mark_namespace_subsets: boolean;
}

/** The root selector spellings the engine accepts; derived from `schema.json`'s `roots` items. */
export const SELECTOR_PREFIXES = [
  "browseName=",
  "namespaceUri=",
  "nodeId=",
  "typeDefinition=",
] as const;

export type SelectorKind = (typeof SELECTOR_PREFIXES)[number];

export function selectorKind(value: string): SelectorKind | null {
  return SELECTOR_PREFIXES.find((prefix) => value.startsWith(prefix)) ?? null;
}

/**
 * Keys the config form may write.  Read from the generated schema so a renamed Python field is a
 * visible failure here rather than a config the engine refuses with a confusing message.
 */
export function schemaKeys(schema: unknown): string[] {
  if (typeof schema !== "object" || schema === null) return [];
  const properties = (schema as { properties?: Record<string, unknown> }).properties;
  return properties === undefined ? [] : Object.keys(properties);
}

/** Unknown keys are refused locally *and* by `LinkerConfig`; both name the YAML spelling. */
export function unknownKeys(config: Record<string, unknown>, schema: unknown): string[] {
  const allowed = new Set(schemaKeys(schema));
  if (allowed.size === 0) return [];
  return Object.keys(config).filter((key) => !allowed.has(key));
}
