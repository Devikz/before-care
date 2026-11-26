import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const switchRole = (page: Page, role: string) => page.getByRole("combobox", {
  name: "Demo workspace",
}).selectOption(role);
async function confirmSource(page: Page, name: string) {
  await switchRole(page, "clinician");
  await page.getByRole("button", { name, exact: true }).click();
  const confirm = page.getByRole("button", { name: "Confirm source meaning" });
  await expect(confirm).toBeDisabled();
  await page.getByRole("checkbox", { name: /I verified that the source supports/ }).check();
  await confirm.click();
  await switchRole(page, "specialist");
}

test("replay moves from an ambiguous note to reviewed diary and mock approval", async ({ page }) => {
  await page.goto("/#/queue");
  await page.getByRole("link", { name: "Open case BC-1024" }).click();
  await expect(page.getByRole("heading", { name: "Lumbar radiofrequency ablation" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Attach existing diary" })).toBeDisabled();
  const review = page.getByRole("button", { name: "Review evidence for Qualifying diagnostic records" });
  await review.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("dialog").getByRole("blockquote")).toContainText(/70–80%/);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(review).toBeFocused();
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Continue replay" }).click();
  await expect(review).toBeFocused();
  await page.getByRole("button", { name: "Attach existing diary" }).click();
  await expect(page.getByRole("button", { name: "Prepare draft" })).toBeDisabled();
  await review.click();
  await expect(page.getByRole("dialog").getByRole("blockquote")).toContainText(/88% index relief/);
  await page.getByRole("button", { name: "Continue replay" }).click();
  await expect(page.getByRole("button", { name: "Prepare draft" })).toBeDisabled();
  await confirmSource(page, "Review evidence for Qualifying diagnostic records");
  await page.getByRole("button", { name: "Prepare draft" }).click();
  await expect(page.getByRole("button", { name: "Approve draft" })).toHaveCount(0);
  await switchRole(page, "reviewer");
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Review queue", exact: true }).click();
  await page.getByRole("link", { name: "Open case BC-1024" }).click();
  await page.getByRole("button", { name: "Approve draft" }).click();
  await page.getByRole("link", { name: "Decisions", exact: true }).click();
  await expect(page.getByText("Draft approved", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Open case BC-1024" }).click();
  await expect(page.getByRole("heading", { name: "Lumbar radiofrequency ablation" })).toBeVisible();
  await switchRole(page, "specialist");
  await page.getByRole("button", { name: "Submit to demo payer" }).click();
  await expect(page.getByText(/^DEMO-AUTH-/)).toBeVisible();
  await page.getByLabel("Appointment date").fill("2027-01-01");
  await expect(page.getByRole("button", { name: "Schedule service" })).toBeDisabled();
  await page.getByLabel("Appointment date").fill("2026-11-19");
  await page.getByRole("button", { name: "Schedule service" }).click();
  await page.getByRole("button", { name: "Record service" }).click();
  await switchRole(page, "finance");
  await expect(page.getByRole("button", { name: "Check reconciliation" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Timeline" })).toBeVisible();
  await expect(page.getByText("Mock approval", { exact: true })).toBeVisible();
  await expect(page.getByText("Evidence reviewed", { exact: true })).toHaveCount(0);
  await expect(page.getByText("Draft prepared", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Reset demo" }).click();
  await expect(page.getByRole("heading", { name: "Work queue" })).toBeVisible();
});

test("permitted workspace changes keep the case and clear open clinical content", async ({ page }) => {
  await page.goto("/#/case/BC-1036");
  await expect(page.getByText("Synthetic data · Simulated permissions", { exact: true })).toBeVisible();
  const context = page.locator(".case-meta");
  const source = page.getByRole("button", { name: /Review evidence for/ }).first();
  await expect(context).toContainText("BC-1036");
  await switchRole(page, "clinician");
  await expect(context).toContainText("BC-1036");
  await source.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByText("View source note", { exact: true })).toBeVisible();
  await page.getByText("View source note", { exact: true }).click();

  // Dispatch the normal selector change even while the modal makes the background inert.
  await page.getByLabel("Demo workspace").selectOption("finance", { force: true });
  await expect(context).toContainText("BC-1036");
  await expect(page).toHaveURL(/#\/case\/BC-1036$/);
  await expect(page.locator("dialog, .note-text, .requirement-list")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Service and authorization" })).toBeVisible();
  await expect(page.getByText(/^Policy BC-FACET/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Check reconciliation" })).toBeEnabled();

  await switchRole(page, "reviewer");
  await expect(context).toContainText("BC-1036");
  await expect(page.locator("dialog")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Check reconciliation" })).toHaveCount(0);
  await source.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("dialog").locator("blockquote")).toBeVisible();
  await expect(page.getByText("View source note", { exact: true })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.evaluate(() => { window.location.hash = "#/case/BC-1062"; });
  await expect(context).toContainText("BC-1062");
  await switchRole(page, "finance");
  await expect(context).toContainText("BC-1062");
  await expect(page.getByText("Awaiting performed service.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Check reconciliation" })).toHaveCount(0);
});

test("unavailable case context returns to the selected workspace", async ({ page }) => {
  const openHash = (hash: string) => page.evaluate(value => { window.location.hash = value; }, hash);
  await page.goto("/#/case/BC-1024");
  await expect(page.locator(".case-meta")).toContainText("BC-1024");

  for (const [role, home, heading] of [
    ["finance", "revenue", "Revenue overview"],
    ["reviewer", "queue", "Review queue"],
    ["management", "overview", "Management overview"],
    ["administrator", "overview", "Administration overview"],
  ]) {
    await switchRole(page, "specialist");
    await openHash("#/case/BC-1024");
    await expect(page.locator(".case-meta")).toContainText("BC-1024");
    await switchRole(page, role!);
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
    await expect(page).toHaveURL(new RegExp("#/" + home + "$"));
    await openHash("#/case/BC-1024");
    await expect(page).toHaveURL(new RegExp("#/" + home + "$"));
    await expect(page.locator(".case-meta, .requirement-list, dialog")).toHaveCount(0);
  }

  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Permissions" }).click();
  await page.getByRole("button", { name: "Remove demo assignment" }).click();
  await switchRole(page, "specialist");
  await openHash("#/case/BC-1024");
  await expect(page.locator(".case-meta")).toContainText("BC-1024");
  await switchRole(page, "clinician");
  await expect(page.getByRole("heading", { name: "Assigned cases" })).toBeVisible();
  await expect(page).toHaveURL(/#\/queue$/);
  await openHash("#/case/BC-1024");
  await expect(page).toHaveURL(/#\/queue$/);
  await expect(page.locator(".case-meta, .requirement-list, dialog")).toHaveCount(0);
});

test("reconciliation keeps the performed units and blocks a mismatch", async ({ page }) => {
  await page.goto("/#/case/BC-1036");
  await switchRole(page, "finance");
  await page.getByRole("button", { name: "Check reconciliation" }).click();
  await expect(page.getByRole("alert")).toContainText("Billed units differ");
  await expect(page.getByRole("button", { name: "Submit demo claim" })).toHaveCount(0);
  await page.getByRole("spinbutton", { name: "Billed units" }).fill("1");
  await page.getByRole("button", { name: "Check reconciliation" }).click();
  await page.getByRole("button", { name: "Submit demo claim" }).click();
  await expect(page.getByText("Simulated claim submitted")).toBeVisible();
});

test("queue filters and keyboard routes remain usable at 390 px", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/queue");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("main")).toBeFocused();
  await page.getByRole("textbox", { name: "Search cases" }).fill("does not exist");
  await expect(page.getByRole("heading", { name: "No matching cases" })).toBeVisible();
  await page.getByRole("button", { name: "Clear search and filters" }).click();
  await page.getByRole("button", { name: "Manual review" }).click();
  await page.getByRole("link", { name: "Open case BC-1031" }).click();
  await expect(page.getByRole("heading", { name: "Manual review" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Prepare draft" })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test("insights uses local sources and calculator state, with accessible routes", async ({ page, baseURL }) => {
  const externalRequests: string[] = [];
  const consoleErrors: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).origin !== baseURL) externalRequests.push(request.url());
  });
  page.on("pageerror", (error) => consoleErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  await page.goto("/#/insights");
  await expect(page.getByText("335,656 / 423,830")).toBeVisible();
  await expect(page.getByText("$715.67").first()).toBeVisible();
  await page.getByRole("combobox", { name: "Authorization paths" }).selectOption("scenario");
  await expect(page.getByText("$728.03").first()).toBeVisible();
  await page.getByRole("spinbutton", { name: "Allowed amount ($)" }).fill("-1");
  await expect(page.getByRole("alert")).toContainText("Enter an amount");
  await page.getByRole("spinbutton", { name: "Allowed amount ($)" }).fill("1000");
  const insights = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(insights.violations).toEqual([]);
  const research = page.getByRole("region", { name: "Research findings" });
  await expect(research.getByRole("meter", { name: "200 per group" })).toHaveAttribute("value", "14.2");
  await expect(research.getByRole("meter", { name: "1,590 per group" })).toHaveAttribute("value", "85.8");
  await expect(research.getByRole("listitem")).toHaveCount(6);
  await research.getByRole("link", { name: "Study methods" }).click();
  await expect(page.getByRole("heading", { name: "Methods" })).toBeVisible();
  await page.getByText("Policy transfer", { exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText(/separate 18-case/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Third-party notices" })).toHaveAttribute("href", "./THIRD_PARTY_NOTICES.txt");
  const methods = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(methods.violations).toEqual([]);
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Work queue", exact: true }).click();
  const queue = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(queue.violations).toEqual([]);
  expect(externalRequests).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test("viewport widths preserve local layouts and direct navigation", async ({ page, baseURL }) => {
  const externalRequests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).origin !== baseURL) externalRequests.push(request.url());
  });
  for (const width of [1440, 1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    for (const [route, heading] of [
      ["queue", "Work queue"], ["case/BC-1024", "Lumbar radiofrequency ablation"],
      ["insights", "Insights"], ["methods", "Methods"],
    ]) {
      await page.goto("/#/" + route);
      await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      if (width === 1440 && route === "case/BC-1024") {
        const report = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
        expect(report.violations).toEqual([]);
      }
      if (process.env.BEFORE_CARE_CAPTURE && (
        (route === "queue" && [1440, 768, 390].includes(width)) ||
        (width === 1440 && route !== "queue")
      )) {
        await page.screenshot({
          path: `${process.env.BEFORE_CARE_CAPTURE}/${route.replace("/", "-")}-${width}.png`,
          fullPage: true,
        });
      }
    }
  }
  expect(externalRequests).toEqual([]);
});

test("mock pend and denial exercise revised evidence and distinct payer paths", async ({ page }) => {
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  async function draft() {
    const review = page.getByRole("button", { name: /Review evidence for.*diagnostic intent/i });
    const evidenceLabel = await review.getAttribute("aria-label");
    await confirmSource(page, evidenceLabel!);
    await button("Prepare draft").click();
    await switchRole(page, "reviewer");
    const version = page.locator(".action-body code");
    await expect(version).toHaveText(/^[a-f0-9]{12}$/);
    return await version.textContent();
  }
  async function submit() {
    await button("Approve draft").click();
    await switchRole(page, "specialist");
    await button("Submit to demo payer").click();
  }
  await page.goto("/#/case/BC-1052");
  const first = await draft();
  await submit();
  await expect(page.getByText(/requested more information by/)).toBeVisible();
  await button("Revise request").click();
  await expect(page.getByText("Existing credential record added.")).toBeVisible();
  const second = await draft();
  expect(second).not.toBe(first);
  await expect(page.getByText(/Version 2 · Payload/)).toBeVisible();
  await submit();
  await expect(page.getByText(/^DEMO-AUTH-/)).toBeVisible();
  await page.goto("/#/case/BC-1054");
  await draft();
  await submit();
  await expect(page.getByText(/returned an administrative denial/)).toBeVisible();
  await button("Request reconsideration").click();
  await button("Replay payer decision").click();
  await expect(page.getByText(/upheld the administrative denial/)).toBeVisible();
});

test("the loaded preview supports all 16 local cases without network access", async ({ context, page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "gpu", { configurable: true, value: undefined });
  });
  await page.goto("/#/queue");
  expect(await page.evaluate(() => typeof navigator.gpu)).toBe("undefined");
  const links = page.getByRole("link", { name: /^Open case BC-/ });
  await expect(links).toHaveCount(16);
  await expect(links.first()).toHaveAccessibleName("Open case BC-1040");
  const routes = await links.evaluateAll(elements => elements.map(element => element.getAttribute("href")!));
  await context.setOffline(true);
  for (const route of routes) {
    await page.evaluate(hash => { location.hash = hash; }, route);
    await expect(page.locator(".case-meta")).toContainText(route.slice("#/case/".length));
    await expect(page.getByRole("heading", { name: "Documentation" })).toBeVisible();
  }
  await page.evaluate(() => { location.hash = "#/case/BC-1062"; });
  await expect(page.getByRole("button", { name: "Schedule service" })).toBeDisabled();
  await expect(page.getByText("Choose a day in the authorization window.")).toBeVisible();
});

test("all simulated roles open and the admin assignment resets", async ({ page }) => {
  await page.goto("/#/queue");
  await switchRole(page, "administrator");
  await page.getByRole("link", { name: "Permissions", exact: true }).click();
  await expect(page.getByText("Limited", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("Restricted", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("Allowed", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Remove demo assignment" }).click();
  await switchRole(page, "clinician");
  await expect(page.getByRole("link", { name: "Open case BC-1024" })).toHaveCount(0);
  await switchRole(page, "reviewer");
  await expect(page.getByRole("heading", { name: "Review queue" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "No drafts awaiting review" })).toBeVisible();
  await page.getByRole("link", { name: "Decisions", exact: true }).click();
  await expect(page.getByText("No recorded decisions")).toBeVisible();
  await switchRole(page, "finance");
  await expect(page.getByRole("heading", { name: "Revenue overview" })).toBeVisible();
  await page.getByRole("link", { name: "Forecasts" }).click();
  await page.getByLabel("Forecast scenario").selectOption("documentation");
  await page.getByRole("combobox", { name: "Week", exact: true }).selectOption({ label: "8" });
  await expect(page.locator("output")).toContainText("Week 8");
  await expect(page.locator("output")).toContainText(/Documentation median.*Reference median/);
  await expect(page.getByText("Weekly total (USD)")).toBeVisible();
  await expect(page.getByText("Documentation 5th–95th percentile")).toBeVisible();
  const week = page.getByRole("combobox", { name: "Week", exact: true });
  await week.focus();
  await expect(week).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByText("Scenario comparison and sensitivity", { exact: true })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Cash sensitivity" })).toBeVisible();
  await switchRole(page, "management");
  await expect(page.getByRole("heading", { name: "Management overview" })).toBeVisible();
  await expect(page.getByRole("link", { name: /open case/ })).toHaveCount(0);
  await page.getByRole("link", { name: "Patient access", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Queue delays" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Cash forecast" })).toHaveCount(0);
  await page.getByRole("combobox", { name: "Clinician urgency" }).selectOption("routine");
  await expect(page.getByRole("table", { name: /Mean p95 wait/ })).toBeVisible();
  await page.getByRole("button", { name: "Reset demo" }).click();
  await switchRole(page, "clinician");
  await expect(page.getByRole("link", { name: "Open case BC-1024" })).toBeVisible();
});

test("static host sends the reviewed security and cache headers", async ({ request, page }) => {
  test.skip(process.env.BEFORE_CARE_CHECK_HEADERS !== "1", "Requires local Pages emulation");
  const entry = await request.get("/");
  expect(entry.ok()).toBe(true);
  const headers = entry.headers();
  expect(headers["content-security-policy"]).toContain("connect-src 'none'");
  expect(headers["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(headers["access-control-allow-origin"]).toBeUndefined();
  expect(headers["x-content-type-options"]).toBe("nosniff");
  expect(headers["referrer-policy"]).toBe("no-referrer");
  expect(headers["cache-control"]).toBe("no-cache");
  await page.goto("/#/methods");
  await expect(page.getByRole("heading", { name: "Methods", exact: true })).toBeVisible();
  const asset = await page.locator('script[type="module"][src]').getAttribute("src");
  const script = await request.get("/" + asset?.replace(/^\.\//, ""));
  expect(script.ok()).toBe(true);
  expect(script.headers()["cache-control"]).toBe("public, max-age=31536000, immutable");
  const notices = await request.get("/THIRD_PARTY_NOTICES.txt");
  expect(notices.ok()).toBe(true);
  expect(await notices.text()).toContain("Lucide Icons and Contributors");
});
