import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test, type Page } from "@playwright/test";

// The spec runs as an ES module, so the fixture path is resolved from this file's URL.
const FIXTURES = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../tests/data");
const UA_BASE = path.join(FIXTURES, "ua_base.xml");
const MACHINERY = path.join(FIXTURES, "machinery.xml");

/** Every request must stay on this origin: the app ships offline, with no CDN and no telemetry. */
async function watchNetwork(page: Page): Promise<string[]> {
  const urls: string[] = [];
  page.on("request", (request) => urls.push(request.url()));
  return urls;
}

test("imports documents and reports the model the engine parsed", async ({ page }) => {
  const urls = await watchNetwork(page);
  await page.goto("/");
  await page.setInputFiles("#step-1 input[type=file]", [UA_BASE, MACHINERY]);

  await expect(page.locator("#step-1 .status-line")).toHaveText("PASSED");
  await expect(page.locator("#step-1")).toContainText("71");
  await expect(page.locator("#step-1 .document-list li")).toHaveCount(2);
  await expect(page.locator("#step-6 .badge[data-state='optional']")).toHaveText("optional");
  await expect(page.locator("#step-6 .badge[data-state='blocked']")).toHaveCount(0);
  await expect(page.locator("#step-6 .badge[data-state='stale']")).toHaveCount(0);
  await expect(page.locator("#step-8 .badge[data-state='blocked']")).toContainText("prerequisite");

  expect(urls.every((url) => url.startsWith("http://localhost:4173"))).toBe(true);
});

test("resolves roots, reduces and exports a hashable NodeSet", async ({ page }) => {
  await page.goto("/");
  await page.setInputFiles("#step-1 input[type=file]", [UA_BASE, MACHINERY]);
  await expect(page.locator("#step-1 .status-line")).toHaveText("PASSED");

  // Steps are an accordion: the control is only reachable once the step is open.
  await page.locator("#step-2 summary").click();
  await page.getByLabel("Find a root by BrowseName or NodeId").fill("MSSControllerInstance");
  const machineRoot = page.locator(".root-candidates li").filter({ hasText: "MSSControllerInstance" });
  await expect(machineRoot.first()).toBeVisible();
  await machineRoot.first().getByRole("button", { name: "Use as only root" }).click();
  await expect(page.locator("#step-2")).toContainText("Configured roots: 1");
  // The engine spells the root identifier itself; the UI renders it escaped, unchanged.
  await expect(page.locator("#step-2 pre")).toContainText("nsu=http://opcfoundation.org/UA/Machinery/;i=2200");

  await page.locator("#step-3 summary").click();
  await page.getByRole("button", { name: "Retention policy" }).click();
  await expect(page.locator("#step-4 .status-line")).toHaveText("PASSED");
  await expect(page.locator("#step-4 .counts")).toContainText("71");
  await expect(page.locator("#step-4 .counts")).toContainText("11");
  await expect(page.locator("#step-4 .counts")).toContainText("7");
  await expect(page.locator("#step-4 .counts")).toContainText("38.9");

  await page.locator("#step-8 summary").click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Write the reduced NodeSet" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toBe("reduced.xml");
  await expect(page.locator("#step-8")).toContainText("SHA-256");
});

test("searches BrowseNames and selects a root by its exact engine-returned NodeId", async ({ page }) => {
  await page.goto("/");
  await page.setInputFiles("#step-1 input[type=file]", [MACHINERY]);
  await expect(page.locator("#step-1 .status-line")).toHaveText("PASSED");

  await page.locator("#step-2 summary").click();
  await page.getByLabel("Find a root by BrowseName or NodeId").fill("MSSControllerInstance");
  const match = page.locator(".root-candidates li").filter({ hasText: "MSSControllerInstance" });
  await expect(match.first()).toBeVisible();
  await match.first().getByRole("button", { name: "Use as only root" }).click();

  await expect(page.locator("#step-2 pre")).toContainText("nsu=http://opcfoundation.org/UA/Machinery/;i=2200");
  await expect(page.locator("#step-1 .badge[data-state='done']")).toHaveText("done");
  await expect(page.locator("#step-2 .root-candidates")).toHaveCount(0);
  await page.locator("#step-3 summary").click();
  await expect(page.locator("#step-3 textarea")).toHaveValue(
    /nodeId=nsu=http:\/\/opcfoundation\.org\/UA\/Machinery\/;i=2200/
  );
  await page.getByRole("button", { name: "Retention policy" }).click();
  await expect(page.locator("#step-4 .status-line")).toHaveText(/^PASSED/);

  await page.locator("#step-8 summary").click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Write the reduced NodeSet" }).click();
  expect((await download).suggestedFilename()).toBe("reduced.xml");
  await expect(page.locator("#step-8 .status-line")).toHaveText("PASSED");
});

test("searches by exact NodeId and adds a dependency without replacing the current root", async ({ page }) => {
  await page.goto("/");
  await page.setInputFiles("#step-1 input[type=file]", [MACHINERY]);
  await expect(page.locator("#step-1 .status-line")).toHaveText("PASSED");

  await page.locator("#step-2 summary").click();
  await page.getByLabel("Find a root by BrowseName or NodeId").fill("MSSControllerInstance");
  const machineRoot = page.locator(".root-candidates li").filter({ hasText: "MSSControllerInstance" });
  await expect(machineRoot.first()).toBeVisible();
  await machineRoot.first().getByRole("button", { name: "Use as only root" }).click();
  await expect(page.locator("#step-2 pre")).toContainText("i=2200");

  await page.getByLabel("Find a root by BrowseName or NodeId").fill(
    "nsu=http://opcfoundation.org/UA/Machinery/;i=2010"
  );
  const match = page.locator(".root-candidates li").filter({ hasText: "i=2010" });
  await expect(match).toBeVisible();
  await match.getByRole("button", { name: "Add root" }).click();

  await expect(page.locator("#step-2")).toContainText("Configured roots: 2");
  await expect(page.locator("#step-2 pre")).toContainText("nsu=http://opcfoundation.org/UA/Machinery/;i=2200");
  await expect(page.locator("#step-2 pre")).toContainText("nsu=http://opcfoundation.org/UA/Machinery/;i=2010");
});

test("split export downloads one ZIP containing the model bundle and manifest", async ({ page }) => {
  await page.goto("/");
  await page.setInputFiles("#step-1 input[type=file]", [MACHINERY]);
  await expect(page.locator("#step-1 .status-line")).toHaveText("PASSED");
  await page.locator("#step-2 summary").click();
  await page.getByLabel("Find a root by BrowseName or NodeId").fill("MSSControllerInstance");
  const machineRoot = page.locator(".root-candidates li").filter({ hasText: "MSSControllerInstance" });
  await expect(machineRoot.first()).toBeVisible();
  await machineRoot.first().getByRole("button", { name: "Use as only root" }).click();
  await page.locator("#step-3 summary").click();
  await page.getByRole("button", { name: "Retention policy" }).click();
  await expect(page.locator("#step-4 .status-line")).toHaveText(/^PASSED/);

  await page.locator("#step-7 summary").click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download split model as ZIP" }).click();
  expect((await download).suggestedFilename()).toBe("bundle.zip");
  await expect(page.locator("#step-7 .status-line")).toHaveText("PASSED");
  await expect(page.locator("#step-7")).toContainText("manifest.json");

  // The worker's MEMFS persists between operations; a second export must replace its prior bundle.
  const secondDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download split model as ZIP" }).click();
  expect((await secondDownload).suggestedFilename()).toBe("bundle.zip");
  await expect(page.locator("#step-7 .status-line")).toHaveText("PASSED");
});

test("a refused configuration names the YAML spelling and blocks export", async ({ page }) => {
  await page.goto("/");
  await page.setInputFiles("#step-1 input[type=file]", [MACHINERY]);
  await expect(page.locator("#step-1 .status-line")).toHaveText("PASSED");

  await page.locator("#step-3 summary").click();
  await page
    .locator("#step-3 textarea")
    .fill("mode: STRICT\nroots:\n  - browseName=MSSControllerType\nno_such_key: 1\n");
  await page.getByRole("button", { name: "Retention policy" }).click();
  await expect(page.locator("#step-3 .operation-error")).toContainText("unknown key 'no_such_key'");

  await page.locator("#step-8 summary").click();
  const exportButton = page.getByRole("button", { name: "Write the reduced NodeSet" });
  await expect(exportButton).toHaveAttribute("aria-disabled", "true");
});

test("switching the locale translates the status vocabulary", async ({ page }) => {
  await page.goto("/");
  await page.setInputFiles("#step-1 input[type=file]", [MACHINERY]);
  await expect(page.locator("#step-1 .status-line")).toHaveText("PASSED");

  await page.getByLabel("Language").selectOption("de");
  await expect(page.locator("#step-1 .status-line")).toHaveText("BESTANDEN");
  await expect(page.locator("#step-2")).toContainText("Wurzeln");
});

test("reset terminates the worker and clears every held document", async ({ page }) => {
  await page.goto("/");
  await page.setInputFiles("#step-1 input[type=file]", [UA_BASE, MACHINERY]);
  await expect(page.locator("#step-1 .document-list li")).toHaveCount(2);

  await page.getByRole("button", { name: "Reset workspace" }).click();
  await expect(page.locator("#step-1 .document-list")).toHaveCount(0);
  await expect(page.locator("#step-1")).toContainText("No document imported yet");
});
