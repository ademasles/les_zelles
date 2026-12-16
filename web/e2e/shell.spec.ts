import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { KEY } from "../playwright.config";
import { DPGF } from "./seed";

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
  await page.addInitScript(() => localStorage.getItem("zelles_lang") || localStorage.setItem("zelles_lang", "en"));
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

test("the workspace opens on the queue, with its progress and one export menu", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  await expect(page.getByRole("heading", { name: "To check", level: 2 })).toBeVisible();
  await expect(page.getByRole("img", { name: /to check, out of \d+/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /To check/ })).toHaveAttribute("aria-current", "page");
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
  await page.getByRole("button", { name: "FR" }).click();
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
  await expect(page.getByRole("heading", { name: "To check", level: 2 })).toBeVisible();
});

test("the tender keeps its DPGF, lists it, and lets it go", async ({ page, isMobile }) => {
  test.skip(isMobile, "the documents panel is on wide screens until the phone step (UI.6)");
  await signIn(page);
  await page.getByRole("link", { name: /Résidence Les Tilleuls/ }).click();
  const files = page.getByRole("region", { name: "Documents" });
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
