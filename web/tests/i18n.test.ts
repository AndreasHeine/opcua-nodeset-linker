import { describe, expect, it } from "vitest";

import {
  escapeText,
  extraKeys,
  interpolate,
  localeOf,
  missingKeys,
  translate,
  TranslationError,
} from "../src/i18n/index";

describe("translation tables", () => {
  it("both locales define exactly the same keys", () => {
    expect(missingKeys("de")).toEqual([]);
    expect(extraKeys("de")).toEqual([]);
    expect(missingKeys("en")).toEqual([]);
  });

  it("an unknown key fails loudly rather than rendering blank", () => {
    expect(() => translate("en", "step.99.title")).toThrowError(TranslationError);
  });

  it("a missing parameter is reported, not left as a placeholder", () => {
    expect(() => interpolate("{count} node{plural}", { count: 3 })).toThrowError(TranslationError);
    expect(interpolate("{count} node{plural}", { count: 3, plural: "s" })).toBe("3 nodes");
  });

  it("the locale falls back to English for anything else", () => {
    expect(localeOf("de")).toBe("de");
    expect(localeOf("fr")).toBe("en");
    expect(localeOf(null)).toBe("en");
  });
});

describe("escaping", () => {
  it("escapes identifiers the engine produced", () => {
    expect(escapeText('<a href="x">&</a>')).toBe("&lt;a href=&quot;x&quot;&gt;&amp;&lt;/a&gt;");
  });

  it("renders an engine message as text, not markup", () => {
    const message = translate("en", "gate.failed", {
      status: "FAILED",
      message: escapeText("<script>alert(1)</script>"),
    });
    expect(message).toBe("FAILED: &lt;script&gt;alert(1)&lt;/script&gt;");
  });
});
