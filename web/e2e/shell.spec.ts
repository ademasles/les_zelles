import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { KEY } from "../playwright.config";
import { readFileSync } from "node:fs";
import { DPGF, SAMPLE } from "./seed";

const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function noViolations(page: Page): Promise<void> {
  const result = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`)).toEqual([]);
}

async function noSideScroll(page: Page): Promise<void> {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  expect(wide).toBeLessThanOrEqual(0);
}

test.beforeEach(async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  // a refused key is a 401 the browser logs by itself; anything else is a fault
  page.on("console", (m) => m.type() === "error" && !m.text().includes("401") && errors.push(m.text()));
  await page.addInitScript(() => localStorage.getItem("zeal_lang") || localStorage.setItem("zeal_lang", "en"));
  (page as Page & { errors?: string[] }).errors = errors;
});

test.afterEach(async ({ page }) => {
  expect((page as Page & { errors?: string[] }).errors).toEqual([]);
});

async function signIn(page: Page): Promise<void> {
  await page.goto("./");
  await page.getByLabel("Your key").fill(KEY);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Tenders", level: 1 })).toBeVisible();
}

test("sign-in says why a key is refused, and passes the checks", async ({ page }) => {
  await page.goto("./");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await noViolations(page);
  await page.getByLabel("Your key").fill("wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("This key is not valid on this server")).toBeVisible();
  await expect(page.getByLabel("Your key")).toHaveAttribute("aria-invalid", "true");
});

test("the tenders list shows the sample tender", async ({ page }) => {
  await signIn(page);
  const row = page.getByRole("link", { name: /Résidence Les Tilleuls/ });
  await expect(row).toBeVisible();
  await expect(page.getByText("Analysed")).toBeVisible();
  await noViolations(page);
  await noSideScroll(page);
});

test("the workspace opens on the summary, with its progress and one export menu", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  await expect(page.getByRole("heading", { name: "Summary", level: 2 })).toBeVisible();
  await expect(page.getByRole("img", { name: /to check, out of \d+/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Summary/ })).toHaveAttribute("aria-current", "page");
  // a tender from its CCTP alone: what the CCTP gives, and the folder it lacks
  const summary = page.locator(".summary");
  await expect(summary.locator(".term").filter({ hasText: "Frame materials" })).toContainText("PVC");
  await expect(summary.locator(".term").filter({ hasText: "Joinery to supply" })).toContainText(/window type/);
  await expect(summary.getByText(/started from its CCTP alone/)).toBeVisible();
  await noViolations(page);
  await noSideScroll(page);

  // the export menu works from the keyboard alone
  const exportButton = page.getByRole("button", { name: "Export" });
  await exportButton.focus();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: /Recap \(\.xlsx\)/ })).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByRole("menuitem", { name: /JSON/ })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(exportButton).toBeFocused();
});

test("the language switch puts the whole screen in French", async ({ page }) => {
  await signIn(page);
  await page.getByRole("button", { name: "FR", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Appels d'offres", level: 1 })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "fr");
  await page.reload();
  await expect(page.getByRole("heading", { name: "Appels d'offres", level: 1 })).toBeVisible();
});

test("an estimator reaches a tender in three actions after the address", async ({ page }) => {
  await page.goto("./");
  await page.getByLabel("Your key").fill(KEY); // 1
  await page.keyboard.press("Enter"); // 2
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click(); // 3
  await expect(page.getByRole("heading", { name: "Summary", level: 2 })).toBeVisible();
});

test("the tender keeps its DPGF, lists it, and lets it go", async ({ page, isMobile }) => {
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  const files = page.getByRole("region", { name: "Documents" });
  if (isMobile) {
    // on a phone the documents fold under the steps; the DPGF itself is tried on desktop
    const toggle = page.getByRole("button", { name: /^Documents/ });
    await expect(files).toBeHidden();
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await expect(files.getByText("CCTP", { exact: true })).toBeVisible();
    await noViolations(page);
    await noSideScroll(page);
    return;
  }
  await expect(files.getByText("CCTP", { exact: true })).toBeVisible();

  const chooser = page.waitForEvent("filechooser");
  await files.getByRole("button", { name: "Add the DPGF" }).click();
  await (await chooser).setFiles(DPGF);
  await expect(files.getByText("DPGF", { exact: true })).toBeVisible();
  await expect(files.getByText(/priced lines read/)).toBeVisible();
  await noViolations(page);

  await files.getByRole("button", { name: "Remove the DPGF" }).click();
  await files.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(files.getByRole("button", { name: "Add the DPGF" })).toBeVisible();
});

test("lines to check are taken, corrected, left out and undone from the keyboard", async ({ page, isMobile }) => {
  test.skip(isMobile, "one project changes the shared tender's review");
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  await page.getByRole("navigation", { name: "Steps" }).getByRole("link", { name: /To check/ }).click();
  await expect(page.getByRole("heading", { name: "To check", level: 2 })).toBeVisible();
  const queue = page.locator(".check-pick");
  await expect(queue.first()).toBeVisible();
  const before = await queue.count();
  expect(before).toBeGreaterThan(1);
  const status = page.getByRole("status");
  await noViolations(page);

  await page.keyboard.press("k");
  await expect(status).toHaveText(/Taken into the recap/);
  await expect(queue).toHaveCount(before - 1);
  await page.keyboard.press("u");
  await expect(status).toHaveText(/Undone/);
  await expect(queue).toHaveCount(before);

  await page.keyboard.press("x");
  await expect(status).toHaveText(/Left out of the recap/);
  await expect(queue).toHaveCount(before - 1);
  await page.keyboard.press("u");
  await expect(queue).toHaveCount(before);

  await page.keyboard.press("c");
  const line = page.getByLabel("The line as it should read");
  await expect(line).toBeFocused();
  await line.fill("Corrected in the browser test");
  await page.keyboard.press("Enter");
  await expect(status).toHaveText(/Corrected and taken/);
  await expect(queue).toHaveCount(before - 1);
  await noViolations(page);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(queue).toHaveCount(before);
});

test("the recap's lines are corrected, removed and brought back", async ({ page, isMobile }) => {
  test.skip(isMobile, "one project changes the shared tender's review");
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  await page.getByRole("link", { name: /Recap/ }).first().click();
  await expect(page.getByRole("heading", { name: "Recap", level: 2 })).toBeVisible();
  const table = page.getByRole("region", { name: "Recap table" });
  await noViolations(page);

  const pvc = table.locator(".recap-line", { hasText: /^PVC/ }).first();
  await pvc.hover();
  await pvc.getByRole("button", { name: "Remove" }).click();
  const removed = table.locator(".recap-line.is-removed", { hasText: "PVC" }).first();
  await expect(removed).toBeVisible();
  await removed.hover();
  await removed.getByRole("button", { name: "Bring it back" }).click();
  await expect(table.locator(".recap-line.is-removed")).toHaveCount(0);

  const kept = table.locator(".recap-line", { hasText: /^PVC/ }).first();
  await kept.hover();
  await kept.getByRole("button", { name: "Correct" }).click();
  await page.getByLabel("The line as it should read").fill("PVC blanc");
  await page.keyboard.press("Enter");
  const edited = table.locator(".recap-line.is-edited", { hasText: "PVC blanc" });
  await expect(edited).toBeVisible();
  await edited.hover();
  await edited.getByRole("button", { name: "Back to the draft" }).click();
  await expect(table.locator(".recap-line.is-edited")).toHaveCount(0);
});

test("a value shows the passage it was read in, beside the step or over it", async ({ page, isMobile }) => {
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  await page.getByRole("link", { name: /Recap/ }).first().click();
  const pane = page.getByRole("complementary", { name: "Source" });
  const line = page.locator(".recap-source", { hasText: /^PVC/ }).first();
  await line.click();
  await expect(pane.getByRole("heading", { level: 2 })).toContainText("Frame material");
  await expect(pane.locator(".source-passage")).toContainText("PVC");
  await expect(pane.locator(".source-value")).toHaveText(/PVC/i);
  await noViolations(page);
  if (isMobile) await noSideScroll(page);
  await pane.getByRole("button", { name: "Close the source" }).click();
  await expect(pane.locator(".source-passage")).toHaveCount(0);
  if (isMobile) await expect(pane).toBeHidden();
});

test("the line being checked shows its source on a wide screen", async ({ page, isMobile }) => {
  test.skip(isMobile, "on a phone the line's passage is in the queue itself");
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  await page.getByRole("navigation", { name: "Steps" }).getByRole("link", { name: /To check/ }).click();
  await expect(page.locator(".check-pick").first()).toBeVisible();
  const pane = page.getByRole("complementary", { name: "Source" });
  await expect(pane.locator(".source-passage")).toBeVisible();
  await page.keyboard.press("ArrowDown");
  const second = (await page.locator(".check-pick").nth(1).locator(".check-value").textContent())!.trim();
  await expect(pane.locator(".source-value")).toHaveText(new RegExp(second.slice(0, 12).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i"));
});

test("the hand-over sheet opens each mark on its values and passages", async ({ page, isMobile }) => {
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  await page.getByRole("link", { name: /Hand-over sheet/ }).first().click();
  await expect(page.getByRole("heading", { name: "Hand-over sheet", level: 2 })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: /Study/ })).toBeVisible();
  const row = page.locator(".sheet-toggle").first();
  await row.click();
  await expect(row).toHaveAttribute("aria-expanded", "true");
  const value = page.locator(".sheet-detail button.sheet-value").first();
  await value.click();
  await expect(page.getByRole("complementary", { name: "Source" }).locator(".source-passage")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Observations (draft)" })).toBeVisible();
  await noViolations(page);
  if (isMobile) await noSideScroll(page);
});

test("all values are searched, and each opens its passage", async ({ page, isMobile }) => {
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  await page.getByRole("link", { name: /All values/ }).first().click();
  const rows = page.locator(".values-table tbody tr");
  await expect(rows.first()).toBeVisible();
  const all = await rows.count();
  expect(all).toBeGreaterThan(5);
  await page.getByRole("searchbox", { name: "Search the values" }).fill("pvc");
  await expect.poll(() => rows.count()).toBeLessThan(all);
  await page.locator(".values-table button.sheet-value", { hasText: /pvc/i }).first().click();
  await expect(page.getByRole("complementary", { name: "Source" }).locator(".source-value")).toHaveText(/pvc/i);
  await noViolations(page);
  if (isMobile) await noSideScroll(page);
});

test("the questions step lists what to ask the client", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  await page.getByRole("link", { name: /Questions to the client/ }).first().click();
  await expect(page.getByRole("heading", { name: "Questions to the client", level: 2 })).toBeVisible();
  await expect(page.locator(".questions li, .sheet > p.small.muted").first()).toBeVisible();
  await noViolations(page);
});

test("the previous page is one click away, and old links land on the new one", async ({ page }) => {
  await page.goto("/next/");
  await expect(page).toHaveURL(/127\.0\.0\.1:\d+\/(#.*)?$/);
  const res = await page.request.get("/classic/");
  expect(res.status()).toBe(200);
});

test("an administrator adds a person, sees their key once, and stops it", async ({ page, isMobile }) => {
  test.skip(isMobile, "one project changes the server's people");
  await signIn(page);
  await page.getByRole("button", { name: /owner/ }).click();
  await page.getByRole("menuitem", { name: /People/ }).click();
  await expect(page.getByRole("heading", { name: "People", level: 1 })).toBeVisible();
  await page.getByLabel("Name").fill("Élodie");
  await page.getByRole("button", { name: "Add" }).click();
  const key = page.locator(".key-once code");
  await expect(key).toHaveText(/\S{30,}/);
  await noViolations(page);
  await page.getByRole("button", { name: "Done" }).click();
  await expect(key).toHaveCount(0);
  const row = page.getByRole("row", { name: /Élodie/ });
  await row.getByRole("button", { name: "Stop the key" }).click();
  await row.getByRole("button", { name: "Stop the key" }).click();
  await expect(row).toContainText(/Key stopped/);
});

test("an administrator deletes a tender after saying so twice", async ({ page, isMobile }) => {
  test.skip(isMobile, "one project changes the server's tenders");
  await signIn(page);
  await expect(page.getByRole("link", { name: /Résidence Les Tilleuls/ })).toBeVisible();
  const before = await page.locator("table.tenders tbody tr").count();
  // a second tender, so the shared sample stays for the other tests
  await page.locator('input[type="file"][accept]').setInputFiles({ name: "spare.md", mimeType: "text/markdown", buffer: Buffer.from("# Lot 05\n\nFenêtres en PVC blanc.\n") });
  await expect(page.locator("table.tenders tbody tr")).toHaveCount(before + 1, { timeout: 20_000 });
  await expect(page.getByRole("row", { name: /spare\.md/ })).toContainText("Analysed", { timeout: 20_000 });
  const row = page.getByRole("row", { name: /spare\.md/ });
  await row.getByRole("button", { name: /Delete/ }).click();
  await noViolations(page);
  await row.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.locator("table.tenders tbody tr")).toHaveCount(before);
});

const RC = [
  "Article 1 - Allotissement",
  "Lot 02 : Gros oeuvre",
  "Lot 05 : Menuiseries extérieures",
  "Article 4 - Visite du site",
  "Une visite des lieux est obligatoire.",
  "Article 5 - Variantes",
  "Les variantes ne sont pas autorisées.",
  "Date et heure limites de réception des offres : 15/01/2027 à 12 h 00.",
].join("\n\n");

test("a tender comes from its folder, its files sorted by kind", async ({ page, isMobile }) => {
  test.skip(isMobile, "one project adds the folder's tender");
  await signIn(page);
  await expect(page.getByRole("link", { name: /Résidence Les Tilleuls/ })).toBeVisible();
  const before = await page.locator("table.tenders tbody tr").count();
  // a folder of its own: the sample CCTP made different, its DPGF and two other pieces
  const cctp = Buffer.concat([readFileSync(SAMPLE), Buffer.from("\n\nDossier complet.\n")]);
  await page.locator('input[type="file"][accept]').setInputFiles([
    { name: "CCTP Lot 05 Menuiseries exterieures.md", mimeType: "text/markdown", buffer: cctp },
    { name: "DPGF Lot 05 Menuiseries exterieures.xlsx", mimeType: "application/octet-stream", buffer: readFileSync(DPGF) },
    { name: "01 RC.md", mimeType: "text/markdown", buffer: Buffer.from(RC) },
    { name: "Reperage amiante.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 amiante") },
  ]);
  await expect(page.locator(".upload").filter({ hasText: "4 files" })).toContainText("Analysed", { timeout: 30_000 });
  await expect(page.locator("table.tenders tbody tr")).toHaveCount(before + 1);
  await page.locator(".upload").getByRole("link", { name: "Open" }).click();
  // the summary first: the lot, the visit, the pieces the folder lacks, the survey to read
  const summary = page.locator(".summary");
  await expect(summary.locator(".term").filter({ hasText: "Joinery lot" })).toContainText("Lot 5: Menuiseries extérieures");
  await expect(summary.locator(".term").filter({ hasText: "Site visit" })).toContainText("mandatory");
  await expect(summary.locator(".term").filter({ hasText: "Offers due" })).toContainText(/2027|closed/);
  await expect(summary.locator(".term").filter({ hasText: "Contract terms (CCAP)" })).toContainText("Not in the folder");
  await expect(summary.locator(".term").filter({ hasText: "Survey pages not read" })).toContainText("Reperage amiante.pdf", { timeout: 15_000 });
  await noViolations(page);
  const files = page.getByRole("region", { name: "Documents" });
  await expect(files.getByText("DPGF", { exact: true })).toBeVisible();
  await expect(files.getByText("Consultation rules")).toBeVisible();
  await files.getByText("Asbestos surveys").click();
  await expect(files.getByRole("link", { name: "Reperage amiante.pdf" })).toBeVisible();
  await noViolations(page);
  // what the consultation rules say, each answer with its passage and file
  await page.getByRole("navigation", { name: "Steps" }).getByRole("link", { name: /Rules and contract/ }).click();
  const terms = page.locator(".terms");
  await expect(terms.locator(".term").filter({ hasText: "Joinery lot" })).toContainText("Lot 5: Menuiseries extérieures");
  await expect(terms.locator(".term").filter({ hasText: "Site visit" })).toContainText("mandatory");
  await expect(terms.locator(".term").filter({ hasText: "Variants" })).toContainText("not allowed");
  await expect(terms.getByRole("link", { name: "01 RC.md" }).first()).toBeVisible();
  await noViolations(page);
  // the asbestos survey: a scan gives no text, so it is to read by hand, never "none"
  await page.getByRole("navigation", { name: "Steps" }).getByRole("link", { name: /Asbestos/ }).click();
  await expect(page.locator(".sheet-why")).toContainText("Reperage amiante.pdf");
  await noViolations(page);
});
