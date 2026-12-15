import { describe, expect, it } from "vitest";

import schema from "../src/config/schema.json";
import { selectorKind, schemaKeys, unknownKeys } from "../src/config/types";

/** The YAML spellings `LinkerConfig` accepts; mirrored here so drift in Python is visible. */
const CONFIG_KEYS = [
  "nodesets",
  "roots",
  "mode",
  "external",
  "output",
  "export",
  "custom",
  "validate_before_export",
  "mark_namespace_subsets",
];

describe("config schema", () => {
  it("lists exactly the fields the engine validates", () => {
    expect(schemaKeys(schema).sort()).toEqual([...CONFIG_KEYS].sort());
  });

  it("forbids keys the engine would refuse", () => {
    expect(schema.additionalProperties).toBe(false);
    expect(unknownKeys({ nodesets: ["a.xml"], roots: ["browseName=X"], no_such_key: 1 }, schema)).toEqual([
      "no_such_key",
    ]);
  });

  it("requires the keys YAML must supply", () => {
    expect(schema.required).toEqual(["nodesets", "roots"]);
    expect(unknownKeys({ nodesets: ["a.xml"], roots: ["browseName=X"] }, schema)).toEqual([]);
  });

  it("spells the modes the engine accepts", () => {
    expect(schema.properties.mode.enum).toEqual(["STRICT", "OPTIONAL_AWARE", "RUNTIME", "CUSTOM"]);
  });

  it("names both custom rule sections", () => {
    const custom = schema.$defs.CustomRulesConfig;
    expect(Object.keys(custom.properties).sort()).toEqual(["exclude", "retain"]);
    expect(custom.additionalProperties).toBe(false);
  });
});

describe("root selectors", () => {
  it("accepts only the spellings the engine parses", () => {
    expect(selectorKind("browseName=MSSControllerType")).toBe("browseName=");
    expect(selectorKind("namespaceUri=http://opcfoundation.org/UA/")).toBe("namespaceUri=");
    expect(selectorKind("nodeId=i=58")).toBe("nodeId=");
    expect(selectorKind("typeDefinition=MSSControllerType")).toBe("typeDefinition=");
    expect(selectorKind("browse=Nope")).toBeNull();
    expect(selectorKind("")).toBeNull();
  });
});
