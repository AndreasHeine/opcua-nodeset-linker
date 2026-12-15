import { de, en, type Messages } from "./messages";

export type Locale = "en" | "de";

const TABLES: Record<Locale, Messages> = { en, de };

/** Missing keys are visible, never silently English: a half-translated UI is a bug. */
export class TranslationError extends Error {}

/**
 * HTML-escape a value that came from the engine.  Identifiers and messages are data, not markup:
 * a BrowseName may contain `<`, `&` or a quote, and the UI must never re-parse it.
 */
export function escapeText(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/** Fill `{placeholder}` slots. Values are escaped by the caller at render time. */
export function interpolate(template: string, params: Record<string, string | number>): string {
  return template.replace(/\{([A-Za-z0-9_]+)\}/g, (_, key: string) => {
    const value = params[key];
    if (value === undefined) throw new TranslationError(`missing parameter {${key}}`);
    return String(value);
  });
}

export function translate(locale: Locale, key: string, params?: Record<string, string | number>): string {
  const table = TABLES[locale];
  const template = table[key] ?? TABLES.en[key];
  if (template === undefined) throw new TranslationError(`unknown translation key: ${key}`);
  return params === undefined ? template : interpolate(template, params);
}

/** Every key must exist in both languages; a test asserts this. */
export function keys(): string[] {
  return Object.keys(TABLES.en);
}

/** Keys one locale does not define — a half-translated UI is a bug, not a fallback. */
export function missingKeys(locale: Locale): string[] {
  return keys().filter((key) => TABLES[locale][key] === undefined);
}

/** Keys a locale defines that English has no name for. */
export function extraKeys(locale: Locale): string[] {
  const english = new Set(keys());
  return Object.keys(TABLES[locale]).filter((key) => !english.has(key));
}

export function localeOf(value: string | null | undefined): Locale {
  return value === "de" ? "de" : "en";
}
