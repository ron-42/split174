import AxeBuilder from "@axe-core/playwright";
import { type Page, expect, test } from "@playwright/test";

const ANSWERS = {
  "bucket:PR-46": { choice: "new_software" },
  "hours:T10": { choice: "hours", hours: { "PR-47/new_software": "8", "PR-47/maintenance": "4" } },
};

const problems = new WeakMap<Page, string[]>();
test.beforeEach(({ page }) => {
  const found: string[] = [];
  problems.set(page, found);
  page.on("console", (message) => message.type() === "error" && found.push(message.text()));
  page.on("pageerror", (error) => found.push(String(error)));
});
test.afterEach(({ page }) => expect(problems.get(page)).toEqual([]));

async function makeCase(page: Page, upTo: "needs_review" | "done") {
  const post = async (path: string, data: object) =>
    (await page.request.post(`/api${path}`, { data })).json();
  const sample = await (await page.request.get("/api/sample")).json();
  const { id } = await post("/cases", sample);
  await post(`/cases/${id}/run`, {});
  const status = async () => (await (await page.request.get(`/api/cases/${id}`)).json()).status;
  await expect.poll(status, { timeout: 20_000 }).toBe("needs_review");
  if (upTo === "done") {
    await post(`/cases/${id}/review`, { answers: ANSWERS, approve: true });
    await expect.poll(status).toBe("done");
  }
  const share = async () => (await post(`/cases/${id}/share`, { active: true })).token as string;
  return { id: id as string, share };
}

/** Tab until something with this name has the focus, like a person without a mouse would. */
async function tabTo(page: Page, name: string | RegExp) {
  for (let press = 0; press < 80; press++) {
    await page.keyboard.press("Tab");
    const label = await page.evaluate(() => {
      const focused = document.activeElement as HTMLElement | null;
      return (focused?.getAttribute("aria-label") ?? focused?.innerText ?? "").trim();
    });
    if (typeof name === "string" ? label === name : name.test(label)) return;
  }
  throw new Error(`Could not reach ${name} with the keyboard`);
}

test("the sample case, start to approved result, with the keyboard only", async ({ page }) => {
  await page.goto("/new");
  await expect(page.getByText("100 hours")).toBeVisible();
  await tabTo(page, "Start split");
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(/\/run$/);
  await expect(page.getByText("100 of 100 hours sorted")).toBeVisible({ timeout: 25_000 });
  await tabTo(page, "Answer 2 questions");
  await page.keyboard.press("Enter");

  await expect(page.getByText("Question 1 of 2")).toBeVisible();
  await page.keyboard.press("1");
  await page.keyboard.press("j");
  await expect(page.getByText("Question 2 of 2")).toBeVisible();
  await page.keyboard.press("1");
  await page.getByRole("spinbutton").first().focus();
  await page.keyboard.type("8");
  await expect(page.getByText("4 hours left to place")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve split" })).toBeDisabled();
  await page.keyboard.press("Tab");
  await page.keyboard.type("4");
  await expect(page.getByText("You approve this")).toBeVisible();
  await expect(page.getByText("$5,120.00")).toBeVisible();
  await page.getByRole("button", { name: "Approve split" }).focus();
  await page.keyboard.press("Enter");

  const part = page.getByRole("button", { name: /^\$720\.00, Maintenance: Fix sales tax/ });
  await expect(part).toBeVisible();
  await tabTo(page, /^\$720\.00, Maintenance: Fix sales tax/);
  await page.keyboard.press("Enter");
  const panel = page.getByRole("dialog");
  await expect(panel.getByText("Sales tax was rounded to whole dollars")).toBeVisible();
  await expect(panel.getByText(/released in v1\.4\.0/)).toBeVisible();
  await expect(panel.getByText("Blind second check")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
  await expect(part).toBeFocused();
});

test("a reload in the middle of a run loses nothing", async ({ page }) => {
  await page.goto("/new");
  const log = page.getByLabel("Time log", { exact: true });
  await log.fill((await log.inputValue()).replaceAll("store", `store ${Date.now()}`));
  await page.getByRole("button", { name: "Start split" }).click();
  await expect(page.getByText("Work found")).toBeVisible();
  await page.reload();
  await expect(page.getByText("100 of 100 hours sorted")).toBeVisible({ timeout: 25_000 });
  await expect(page.getByRole("listitem").filter({ hasText: "#46" })).toHaveCount(1);
});

test("uploading a file clears the sample, so the two are never mixed", async ({ page }) => {
  await page.goto("/new");
  await page.getByLabel("Choose a file for the invoice").setInputFiles({
    name: "mine.csv",
    mimeType: "text/csv",
    buffer: Buffer.from('description,hours,rate,amount\nBackend,10,50,"500,00"\n'),
  });
  await expect(page.getByText("Your own data")).toBeVisible();
  await expect(page.getByLabel("Public GitHub repo")).toHaveValue("");
  await expect(page.getByLabel("Time log", { exact: true })).toHaveValue("");
  await expect(page.getByText(/not a number: '500,00'/)).toBeVisible(); // never read as 50,000
});

test("approving in one tab moves the other tab on", async ({ page, context }) => {
  const sample = await (await page.request.get("/api/sample")).json();
  const { id } = await (await page.request.post("/api/cases", { data: sample })).json();
  await page.request.post(`/api/cases/${id}/run`);
  await page.goto(`/c/${id}/run`);
  await page.getByRole("link", { name: /Answer/ }).click();
  await page.getByText("Question 1 of 2").waitFor();
  const other = await context.newPage();
  await other.goto(`/c/${id}/review`);
  await other.getByText("Question 1 of 2").waitFor();
  const { questions } = await (await page.request.get(`/api/cases/${id}`)).json();
  const answers = Object.fromEntries(
    questions.map((question: { id: string }) => [question.id, { choice: "new_software" }]),
  );
  await page.request.post(`/api/cases/${id}/review`, { data: { answers, approve: true } });
  await other.keyboard.press("1");
  await expect(other).toHaveURL(new RegExp(`/c/${id}$`));
});

test("very long names stay inside a phone screen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const sample = await (await page.request.get("/api/sample")).json();
  const data = { ...sample, client: "W".repeat(200), number: "9".repeat(100) };
  const { id } = await (await page.request.post("/api/cases", { data })).json();
  for (const path of ["/", `/c/${id}/run`]) {
    await page.goto(path);
    await expect(page.getByText(/WWWW/).first()).toBeVisible();
    const extra = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    expect(extra, path).toBeLessThanOrEqual(0);
  }
});

test("a client asks, flags a part, and loses access when the link is turned off", async ({ page }) => {
  const { id, share } = await makeCase(page, "done");
  await page.goto(`/s/${await share()}`);
  await expect(page.getByRole("navigation")).toHaveCount(0);

  await page.getByLabel("Your question").fill("Why is the gift cards checkout work new software?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await page.getByRole("button", { name: "Add gift cards to checkout", exact: true }).click();
  await expect(page.getByRole("dialog").getByText("$800.00")).toBeVisible();
  await page.getByRole("button", { name: "This looks wrong" }).click();
  await page.getByLabel("What looks wrong?").fill("Ten hours seems long");
  await page.getByRole("button", { name: "Send to the contractor" }).click();
  await expect(page.getByText(/^Sent\./)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();

  await page.getByLabel("Your question").fill("Should I file this in March?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByText("Waiting for the contractor to reply.")).toHaveCount(2);

  const inbox = await (await page.request.get("/api/inbox")).json();
  const mine = inbox.find((item: { case_id: string }) => item.case_id === id);
  await page.request.post(`/api/inbox/${mine.id}/reply`, { data: { reply: "Ask your CPA." } });
  await expect(page.getByText("Ask your CPA.")).toBeVisible({ timeout: 15_000 }); // no reload

  await page.request.post(`/api/cases/${id}/share`, { data: { active: false } });
  await page.reload();
  await expect(page.getByText("This link doesn't work any more.")).toBeVisible();
  problems.set(page, []); // the browser logs the 404 itself
});

test("the CPA report prints on one page", async ({ page }) => {
  const { id } = await makeCase(page, "done");
  await page.goto(`/c/${id}/report`);
  await expect(page.getByText("Evidence for every dollar")).toBeVisible();
  const pdf = (await page.pdf({ format: "Letter", printBackground: true })).toString("latin1");
  expect(pdf.match(/\/Type\s*\/Page\b(?!s)/g)).toHaveLength(1);
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`every view, ${colorScheme}: no sideways scroll on a phone, no accessibility errors`, async ({
    browser,
  }) => {
    test.setTimeout(90_000);
    const context = await browser.newContext({
      colorScheme,
      viewport: { width: 390, height: 844 },
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
    const open = await makeCase(page, "needs_review");
    const done = await makeCase(page, "done");
    const views: Record<string, string> = {
      "/": "Invoices",
      "/new": "What we read",
      [`/c/${open.id}/run`]: "Work found",
      [`/c/${open.id}/review`]: "Question 1 of 2",
      [`/c/${done.id}`]: "First-year deduction",
      [`/c/${done.id}?part=L1.3`]: "Who decided",
      [`/c/${done.id}/report`]: "Evidence for every dollar",
      [`/s/${await done.share()}`]: "Ask about this split",
      "/evals": "Measured against",
      "/ops": "Running now",
      "/ops?tab=inbox": "Inbox",
      "/demo": "Finished reading",
    };
    for (const [path, text] of Object.entries(views)) {
      await page.goto(path);
      await expect(page.getByText(text).first(), path).toBeVisible();
      const extra = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(extra, `${path} scrolls sideways`).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).analyze();
      const found = violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(" ")}`);
      expect(found, path).toEqual([]);
    }
    expect(errors).toEqual([]);
    await context.close();
  });
}
