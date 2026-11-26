import assert from "node:assert/strict";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { chromium } from "playwright";

const directory = process.env.BEFORE_CARE_CAPTURE;
const workspace = process.env.BEFORE_CARE_WORKSPACE;
if (!directory || !workspace) throw new Error("Set a fresh capture directory and verification workspace.");
const credentials = JSON.parse(await readFile(join(workspace, "sign-in.json"), "utf8"));
const replay = "http://127.0.0.1:4175";
const workbench = process.env.BEFORE_CARE_WORKBENCH_URL ?? "http://127.0.0.1:4311";
const widths = [1440, 1024, 768, 390, 320];
const tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const result = { widths, accessibilityTags: tags, views: [], interactionChecks: [], interactionFailures: [], unexpectedEvents: [] };
await mkdir(directory, { recursive: false });
const browser = await chromium.launch({
  executablePath: process.env.BEFORE_CARE_BROWSER,
});

async function trackPage(context, origin) {
  const page = await context.newPage();
  page.on("request", (request) => {
    if (new URL(request.url()).origin !== origin) {
      result.unexpectedEvents.push({ origin, kind: "cross-origin request" });
    }
  });
  page.on("pageerror", () => result.unexpectedEvents.push({ origin, kind: "page exception" }));
  page.on("console", (message) => {
    if (message.type() === "error" && message.text().includes("Content Security Policy")) {
      result.unexpectedEvents.push({ origin, kind: "Content Security Policy error" });
    }
  });
  return page;
}

async function inspect(page, view, width, capture) {
  const dimensions = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }));
  const audit = await new AxeBuilder({ page }).withTags(tags).analyze();
  const screenshot = capture ? `${view}-${width}.png` : null;
  if (screenshot) await page.screenshot({ path: join(directory, screenshot) });
  result.views.push({
    view,
    width,
    ...dimensions,
    screenshot,
    violations: audit.violations.map(({ id, nodes, impact }) => ({
      id, impact, targets: nodes.map(({ target }) => target),
    })),
  });
}

async function checkReplay(context) {
  const page = await trackPage(context, replay);
  const routes = [
    ["queue", "Work queue"],
    ["case/BC-1024", "Lumbar radiofrequency ablation"],
    ["insights", "Insights"],
    ["methods", "Methods"],
  ];
  for (const width of widths) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 1000 });
    for (const [route, title] of routes) {
      await page.goto(`${replay}/#/${route}`);
      await page.getByRole("heading", { name: title, exact: true }).waitFor();
      const view = route.startsWith("case/") ? "case" : route;
      await inspect(page, `replay-${view}`, width, [1440, 1024, 390].includes(width));
    }
  }

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${replay}/#/case/BC-1024`);
  const opener = page.getByRole("button", {
    name: "Review evidence for Qualifying diagnostic records",
  });
  await opener.focus();
  await page.keyboard.press("Enter");
  const drawer = page.getByRole("dialog");
  await drawer.waitFor();
  assert.ok(await page.evaluate(() => document.activeElement?.closest("dialog")?.open));
  await inspect(page, "replay-evidence", 390, true);
  await page.keyboard.press("Escape");
  await drawer.waitFor({ state: "hidden" });
  const restored = await opener.evaluate((element) => element === document.activeElement);
  const check = "Keyboard opens and closes the mobile evidence drawer and restores focus.";
  (restored ? result.interactionChecks : result.interactionFailures).push(check);
}

async function checkWorkbench(context) {
  const page = await trackPage(context, workbench);
  await page.goto(`${workbench}/local`);
  await page.getByRole("heading", { name: "Sign in", exact: true }).waitFor();
  for (const width of widths) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 1000 });
    await inspect(page, "workbench-sign-in", width, [1440, 390].includes(width));
  }
  await page.getByLabel("Username").fill("specialist");
  await page.getByLabel("Password").fill(credentials.specialist.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  const first = page.getByRole("button", { name: "Synthetic lumbar case 01", exact: true });
  const navigate = (name) => page.getByRole("button", { name, exact: true }).click();
  for (const width of widths) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 1000 });
    await first.waitFor();
    const capture = [1440, 1024, 390].includes(width);
    await inspect(page, "workbench-queue", width, capture);
    await first.click();
    await page.getByRole("heading", { name: "Case activity" }).waitFor();
    await inspect(page, "workbench-case", width, capture);
    await navigate("Insights");
    await page.getByRole("region", { name: "Research findings" }).waitFor();
    await page.getByText("Traditional Medicare fee-for-service · Federal fiscal year 2024", { exact: true }).waitFor();
    await page.getByText("335,656 / 423,830", { exact: true }).waitFor();
    await inspect(page, "workbench-insights", width, capture);
    await navigate("Methods");
    await page.getByRole("heading", { name: "Methods", exact: true }).waitFor();
    await inspect(page, "workbench-methods", width, capture);
    await navigate("Work queue");
  }
  await first.click();
  await navigate("Resolve coverage");
  await navigate("Find evidence");
  await page.getByText("Evidence generated for review.", { exact: true }).waitFor();
  await navigate("Sign out");
  await page.getByRole("heading", { name: "Sign in", exact: true }).waitFor();
  await page.getByLabel("Username").fill("reviewer");
  await page.getByLabel("Password").fill(credentials.reviewer.password);
  await navigate("Sign in");
  await first.click();
  const source = page.locator(".local-evidence-list li")
    .filter({ has: page.getByText("Awaiting clinician", { exact: true }) }).first().getByRole("button");
  const dialog = page.getByRole("dialog", { name: "Source evidence" });
  for (const width of widths) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 1000 });
    await source.click();
    await dialog.waitFor();
    assert.ok(await dialog.getByRole("button", { name: "Confirm source meaning" }).isDisabled());
    await inspect(page, "workbench-confirmation", width, true);
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    assert.ok(await source.evaluate((element) => element === document.activeElement));
  }
  await navigate("Sign out");
  await page.getByRole("heading", { name: "Sign in", exact: true }).waitFor();
  result.interactionChecks.push("Authenticated navigation, role-specific case view and sign-out work across widths.");
  result.interactionChecks.push("Clinician confirmation is unchecked initially, with keyboard focus restored.");
}

try {
  const replayContext = await browser.newContext({ reducedMotion: "reduce" });
  await checkReplay(replayContext);
  await replayContext.close();
  const workbenchContext = await browser.newContext({ reducedMotion: "reduce" });
  await checkWorkbench(workbenchContext);
  await workbenchContext.close();
} finally {
  await browser.close();
  await writeFile(join(directory, "views.json"), JSON.stringify(result, null, 2) + "\n", { flag: "wx" });
}
const issues = result.views.filter(({ width, client, content, violations }) =>
  client !== width || content > client || violations.length);
assert.deepEqual(issues, []);
assert.deepEqual(result.unexpectedEvents, []);
assert.deepEqual(result.interactionFailures, []);
console.log(`Verified ${result.views.length} views, including the mobile evidence drawer, across ${widths.length} widths.`);
