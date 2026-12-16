import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { KEY } from "../playwright.config";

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
