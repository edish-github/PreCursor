import { readFileSync } from "node:fs";
import { type Page, expect, test } from "@playwright/test";

const HEADLIGHTS = "/?q=headlights+go+out+at+night";

async function example(page: Page) {
  await page.goto("/cases");
  await page.getByRole("button", { name: /Kia Sorento/ }).click();
  await expect(page.getByRole("navigation", { name: "Steps of this case" })).toBeVisible();
}
const step = (page: Page, name: string) =>
  page.getByRole("navigation", { name: "Steps of this case" }).getByRole("link", { name }).click(); // prettier-ignore

test("a question leads to a decision and a file someone else can check", async ({ page, browser }) => {
  await page.goto("/");
  await page.getByRole("searchbox").or(page.getByLabel("Describe a problem in your own words")).first().fill("headlights go out at night");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Six cars stand out.");
  await page.getByRole("button", { name: "Read the Kia Sorento reports" }).click();

  await expect(page.getByText("1 of 39")).toBeVisible();
  await page.getByRole("button", { name: "Something else" }).click();
  await expect(page.getByText("Thirty-eight reports remain, and the car still stands out.")).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await page.getByRole("button", { name: "Same problem" }).click();
  await expect(page.getByText("2 of 39, thirty-eight left to read")).toBeVisible();

  await step(page, "Compare");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("An average car would have three reports. This one has thirty-nine.");
  await step(page, "Doubt");
  await expect(page.getByText("No US recall found")).toBeVisible();
  await page.getByRole("listitem").filter({ hasText: "Maker's notice SC330" }).getByRole("button", { name: "Keep" }).click();
  await step(page, "Compare");
  if (!test.info().project.name.includes("phone")) await expect(page.getByText("Maker's notice SC330, January 2025")).toBeVisible();

  await step(page, "Decide");
  await expect(page.getByText("Thirty-eight reports have not been read.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Record decision" })).toBeDisabled();
  await page.getByRole("radio", { name: /Raise it/ }).check();
  await page.getByLabel("Why").fill("Losing all light at speed is dangerous.");
  await page.getByRole("button", { name: "Record decision" }).click();
  await expect(page.getByText("Raised for a closer look")).toBeVisible();

  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.getByRole("button", { name: "Copy link" }).click();
  await expect(page.getByRole("button", { name: "Link copied" })).toBeVisible();
  const link = await page.evaluate(() => navigator.clipboard.readText());
  const stranger = await (await browser.newContext()).newPage();
  await stranger.goto(link);
  await expect(stranger.getByText("Losing all light at speed is dangerous.")).toBeVisible();
  await expect(stranger.getByText(/Thirty-nine reports, where about three would be usual/)).toBeVisible();
  await expect(stranger.getByText("Thirty-eight reports have not been read.")).toBeVisible();
});

test("the numbers in a shared file come from the server, not from the link", async ({ page }) => {
  await page.goto("/file#not-a-real-link");
  await expect(page.getByRole("heading", { name: "This link is incomplete." })).toBeVisible();
  const forged = await page.evaluate(async () => {
    const file = {
      text: "x", groups: [["headlight"], ["night"]], make: "KIA", family: "SORENTO", first: 2016, last: 2018,
      reports: 9000, kept: [{ from: "Fake", day: "", what: "click", url: "javascript:alert(1)", quote: "" }],
    }; // prettier-ignore
    const stream = new Blob([JSON.stringify(file)]).stream().pipeThrough(new CompressionStream("deflate-raw"));
    const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
    return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
  });
  await page.goto("about:blank");
  await page.goto(`/file#${forged}`);
  await expect(page.getByText("Why it stands out")).toBeVisible();
  await expect(page.getByText("9000")).toHaveCount(0);
  await expect(page.locator('a[href^="javascript"]')).toHaveCount(0);
});

test("each finished example opens on the report it quotes, word for word", async ({ page }) => {
  for (const name of ["Hyundai Palisade", "Kia Sorento"]) {
    await page.goto("/cases");
    const card = page.getByRole("button", { name: new RegExp(name) });
    const quote = (await card.locator(".owners").textContent())!.replace(/^“|”$/g, "");
    await card.click();
    await expect(page.getByRole("group", { name: "The owner's words" })).toContainText(quote);
  }
});

test("the home page leads to a finished case", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "go through a finished case" }).click();
  await expect(page.getByText("NHTSA complaint 11634742")).toBeVisible();
});

test("the worked example recounts and says where it came from", async ({ page }) => {
  await example(page);
  await step(page, "Compare");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("An average car would have three reports. This one has thirty-seven.");
  await page.getByRole("button", { name: "Go back in time" }).click();
  const month = page.getByRole("slider", { name: "Month" });
  await month.fill("7");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("By August 2023");
  await expect(page.getByText("It stands out from")).toHaveCount(0);
  await month.fill("8");
  await expect(page.getByText("It stands out from September 2023")).toBeVisible();
});

test("the case that ended in a recall still counts the way we describe it", async ({ page }) => {
  await page.goto("/proof");
  const events = page.getByRole("listitem");
  await expect(events.filter({ hasText: "It stands out" })).toContainText("January 2024");
  await expect(events.filter({ hasText: "NHTSA investigates" })).toContainText("August 2024");
  await expect(events.filter({ hasText: "The recall" })).toContainText("September 2025");
  await page.getByRole("button", { name: "Go through it" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("An average car would have six reports. This one has 117.");
  await step(page, "Read");
  await expect(page.getByText("31 of 129")).toBeVisible();
  // Every report is marked, and the ones the note names are among those that fit.
  await step(page, "Doubt");
  await expect(page.getByText("117 fit. Twelve set aside.")).toBeVisible();
});

test("the AI's reading waits for the person's, and never changes the count", async ({ page }) => {
  await page.goto("/cases");
  await page.getByText("Hyundai Palisade").first().click();
  await expect(page.getByText("31 of 129")).toBeVisible();
  for (let back = 31; back > 2; back--) await page.keyboard.press("ArrowUp");
  await expect(page.getByText("A second AI read this differently.")).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByRole("button", { name: "Same problem" })).toBeVisible();
  await expect(page.getByText("A second AI read this")).toHaveCount(0);
  await page.getByRole("button", { name: "Something else" }).click();
  await expect(page.getByText("Set aside. 117 reports remain")).toBeVisible();
});

test("the reports download as a spreadsheet, with what the person decided", async ({ page, isMobile }) => {
  test.skip(isMobile, "offered on wider screens");
  await example(page);
  await step(page, "Decide");
  await page.getByRole("button", { name: "Record decision" }).click();
  const waiting = page.waitForEvent("download");
  await page.getByRole("button", { name: "Reports as a spreadsheet" }).click();
  const file = await waiting;
  expect(file.suggestedFilename()).toBe("precursor-kia-sorento-2016-2018.csv");
  const text = readFileSync(await file.path(), "utf8");
  expect(text.match(/"set aside"/g)).toHaveLength(2);
  expect(text.match(/"same"/g)).toHaveLength(37);
});

test("a record from somewhere else can be added in full view", async ({ page }) => {
  await example(page);
  await step(page, "Doubt");
  await page.getByRole("button", { name: "Add a record from somewhere else" }).click();
  await expect(page.getByRole("button", { name: "Add it" })).toBeInViewport();
  await page.getByLabel("Where it is from").fill("Owner forum");
  await page.getByLabel("What it says").fill("A thread about the same switch.");
  await page.getByLabel("Link").fill("http://example.com");
  await page.getByRole("button", { name: "Add it" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "https://" })).toBeVisible();
  await page.getByLabel("Link").fill("");
  await page.getByRole("button", { name: "Add it" }).click();
  await expect(page.getByText("A thread about the same switch.")).toBeVisible();
  await step(page, "Decide");
  await page.getByRole("button", { name: "Record decision" }).click();
  await expect(page.getByText("A thread about the same switch.")).toBeVisible();
});

test("the keyboard can sort reports", async ({ page, isMobile }) => {
  test.skip(isMobile, "phones swipe instead");
  await page.goto(HEADLIGHTS);
  await page.getByRole("button", { name: "Read the Kia Sorento reports" }).click();
  await expect(page.getByText("1 of 39")).toBeVisible();
  await page.keyboard.press("s");
  await expect(page.getByText(/^2 of 39/)).toBeVisible();
  await page.keyboard.press("x");
  await expect(page.getByText("Set aside. Thirty-eight reports remain")).toBeVisible();
  await page.keyboard.press("z");
  await expect(page.getByText("Set aside. Thirty-eight reports remain")).toHaveCount(0);
});

test("words can be changed, and the result follows", async ({ page }) => {
  await page.goto(HEADLIGHTS);
  await page.getByRole("button", { name: "Change words" }).click();
  await page.getByRole("button", { name: "Remove dark" }).click();
  await page.getByRole("button", { name: "Search again" }).click();
  await expect(page).toHaveURL(/g=night(&|$)/);
  await expect(page.getByText("Looking for headlight, out or off and night.")).toBeVisible();
});

test("naming a car opens that car and doesn't search for its name", async ({ page }) => {
  await page.goto("/?q=kia+optima+headlights+go+out+at+night");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Kia Optima, 2016 to 2018.");
  await expect(page.getByText(/Looking for/)).not.toContainText("optima");
});

test("every way of finding nothing says what to do next", async ({ page }) => {
  await page.goto("/?q=submarine+periscope");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("No one has written that.");
  await page.goto("/?q=my+car");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("We need a word that says what went wrong.");
  for (const nothing of ["a", "🔥", "honda crv"]) {
    await page.goto(`/?q=${encodeURIComponent(nothing)}`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("We need a word that says what went wrong.");
  }
  await page.goto("/case/nothere/read");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("This case isn't in this browser.");
  await page.goto("/nowhere");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("There is nothing at this address.");
});

test("a failed request can be tried again", async ({ page }) => {
  let broken = true;
  await page.route("**/api/v1/word-tests?*", (route) => (broken ? route.abort() : route.continue()));
  await page.goto(HEADLIGHTS);
  await expect(page.getByRole("alert")).toContainText("We couldn't reach the server");
  broken = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Six cars stand out.");
});

test("a screen that breaks says so instead of going blank", async ({ page }) => {
  await page.route("**/api/v1/word-tests?*", (route) => route.fulfill({ json: { vehicles: 1 } }));
  await page.goto(HEADLIGHTS);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Something went wrong on this page.");
  await page.unroute("**/api/v1/word-tests?*");
  await page.getByRole("button", { name: "Load the page again" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Six cars stand out.");
});

test("the replay names a car only once it stands out", async ({ page }) => {
  const listed = await (await page.request.get("/api/v1/signals?mechanism=key-contact-shutoff&limit=1")).json();
  if (!listed.items.length) {
    await page.goto("/proof/replay");
    await expect(page).toHaveURL(/\/proof$/);
    return;
  }
  await page.goto("/proof/replay");
  const month = page.getByRole("slider", { name: "Month" });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("October 2004.");
  await expect(page.getByText("No one has reported it yet")).toBeVisible();
  await expect(page.locator(".hill")).toHaveCount(0);
  const signal = await (await page.request.get("/api/v1/signals/key-contact-shutoff--jeep-grand-cherokee")).json();
  const [year, number] = signal.corrected_month.split("-").map(Number);
  await month.fill(String((year - 2003) * 12 + number - 2));
  await expect(page.locator(".hill")).toHaveCount(0);
  await month.fill(String((year - 2003) * 12 + number - 1));
  await expect(page.locator(".hill")).toHaveText("Jeep Grand Cherokee");
});

test("without WebGL the cars are still listed", async ({ page }) => {
  await page.addInitScript(() => {
    const get = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: never[]) {
      return kind === "webgl" ? null : get.call(this, kind as "2d", ...rest);
    } as typeof get;
  });
  await page.goto(HEADLIGHTS);
  await page.getByRole("button", { name: "List" }).click();
  await page.getByRole("button", { name: /Acura RDX 2015/ }).click();
  await expect(page.getByText(/of 27/)).toBeVisible();
});

/** Opens a case for another car at one step, without searching for it first. */
async function caseOf(page: Page, step: string, change: object) {
  await example(page);
  await page.evaluate((change) => {
    const [c] = JSON.parse(localStorage.getItem("precursor.cases.1")!);
    const fresh = { ...c, marks: {}, notes: {}, kept: [], finding: null, decision: null, example: false, ...change };
    localStorage.setItem("precursor.cases.1", JSON.stringify([fresh]));
  }, change);
  await page.goto(page.url().replace("/read", `/${step}`));
}

test("a recall that shares only everyday words is mentioned, not denied", async ({ page }) => {
  const groups = [["engine"], ["seized", "knocking", "bearing", "bearings", "rod"]];
  await caseOf(page, "doubt", { make: "KAWASAKI", family: "NINJA ZX-6R", first: 2024, last: 2026, groups });
  await expect(page.getByText("No US recall is a close match")).toBeVisible();
  await page.getByRole("button", { name: "Show others for this car" }).click();
  await expect(page.getByText("Recall 25V376000")).toBeVisible();
});

test("two tabs on one case don't answer each other", async ({ page }) => {
  await example(page);
  const second = await page.context().newPage();
  await second.goto(page.url().replace("/read", "/doubt"));
  await expect(second.getByRole("heading", { level: 1 })).toBeVisible();
  const events = await page.evaluate(
    () =>
      new Promise<number>((done) => {
        let n = 0;
        addEventListener("storage", () => n++);
        setTimeout(() => done(n), 800);
      }),
  );
  expect(events).toBeLessThan(5);
  // Each tab's edits survive the other's.
  await second.getByLabel("Your note").fill("Written in the second tab");
  await page.keyboard.press("x");
  await expect(page.getByText(/Set aside\./)).toBeVisible();
  await second.reload();
  await expect(second.getByLabel("Your note")).toHaveValue("Written in the second tab");
});

test("a changed link can't pass as our example", async ({ page }) => {
  await example(page);
  await page.goto(page.url().replace("/read", "/file"));
  await expect(page.getByText("prepared by the Precursor team")).toBeVisible();
  const [real, forged] = await page.evaluate(async () => {
    const pack = async (file: unknown) => {
      const stream = new Blob([JSON.stringify(file)]).stream().pipeThrough(new CompressionStream("deflate-raw"));
      const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
      return btoa(Array.from(bytes, (b) => String.fromCharCode(b)).join("")).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
    };
    const file = JSON.parse(localStorage.getItem("precursor.cases.1")!)[0];
    return [await pack(file), await pack({ ...file, finding: "Changed by someone else", example: true })];
  });
  await page.goto(`/file#${real}`);
  await expect(page.getByText("prepared by the Precursor team")).toBeVisible();
  // Opening a second link in the same tab shows the second file.
  await page.goto(`/file#${forged}`);
  await expect(page.getByRole("heading", { name: "Changed by someone else" })).toBeVisible();
  await expect(page.getByText("prepared by the Precursor team")).toHaveCount(0);
  await page.getByRole("button", { name: "Check it yourself" }).click();
  await expect(page.getByText("1 of 39")).toBeVisible();
  await expect(page.getByRole("button", { name: "Same problem" })).toBeVisible();
});

test("going back in time works when the first report is recent", async ({ page }) => {
  const groups = [["screen", "display"], ["blank", "black", "dark"]];
  await caseOf(page, "compare", { family: "EV9", first: 2026, last: 2026, groups });
  await page.getByRole("button", { name: "Go back in time" }).click();
  const slider = page.getByRole("slider", { name: "Month" });
  await expect(slider).toBeVisible();
  expect((await slider.boundingBox())!.width, "wide enough to drag").toBeGreaterThan(250);
});

test("model years without a report say so, and a decision doesn't carry over", async ({ page }) => {
  await example(page);
  await step(page, "Compare");
  await page.getByRole("button", { name: /^Model years/ }).click();
  await page.getByRole("button", { name: /^2023/ }).first().click();
  await step(page, "Read");
  await expect(page.getByRole("heading", { name: "No reports to read." })).toBeVisible();
  await page.goto(page.url().replace("/read", "/file"));
  await expect(page.getByText("No decision recorded yet.")).toBeVisible();
});
