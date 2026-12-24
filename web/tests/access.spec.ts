import AxeBuilder from "@axe-core/playwright";
import { type Page, expect, test } from "@playwright/test";

const example = async (page: Page, step?: string) => {
  await page.goto("/cases");
  await page.getByRole("button", { name: "Open a finished example" }).click();
  if (step) await page.getByRole("navigation", { name: "Steps of this case" }).getByRole("link", { name: step }).click();
};

const PLACES: Record<string, (page: Page) => Promise<unknown>> = {
  ask: (page) => page.goto("/"),
  result: async (page) => {
    await page.goto("/?q=headlights+go+out+at+night");
    await expect(page.getByRole("button", { name: "Kia Sorento", exact: true })).toBeVisible();
  },
  words: async (page) => {
    await page.goto("/?q=headlights+go+out+at+night");
    await page.getByRole("button", { name: "Change words" }).click();
  },
  read: (page) => example(page),
  compare: (page) => example(page, "Compare"),
  doubt: (page) => example(page, "Doubt"),
  decide: (page) => example(page, "Decide"),
  file: async (page) => {
    await example(page, "Decide");
    await page.getByRole("button", { name: "Record decision" }).click();
  },
  cases: async (page) => {
    await example(page);
    await page.goto("/cases");
  },
  proof: (page) => page.goto("/proof"),
  replay: (page) => page.goto("/proof/replay"),
  reader: (page) => page.goto("/proof/reader"),
};

for (const [name, open] of Object.entries(PLACES)) {
  test(`${name} has no accessibility faults and fits the screen`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
    // Colours are measured once nothing is fading.
    await page.emulateMedia({ reducedMotion: "reduce" });
    await open(page);
    await page.waitForLoadState("networkidle");
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeAttached();
    const found = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
    expect(found.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
    expect(errors).toEqual([]);
  });
}
