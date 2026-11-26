import assert from "node:assert/strict";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { chromium } from "playwright";

const directory = process.env.BEFORE_CARE_CAPTURE;
const workspace = process.env.BEFORE_CARE_WORKSPACE;
if (!directory || !workspace) throw new Error("Set a fresh capture directory and synthetic workspace.");
const credentials = JSON.parse(await readFile(join(workspace, "sign-in.json"), "utf8"));
const demo = process.env.BEFORE_CARE_PREVIEW_URL || "http://127.0.0.1:4173";
const local = process.env.BEFORE_CARE_WORKBENCH_URL || "http://127.0.0.1:4311";
const widths = [1440, 1024, 768, 390, 320];
const roles = ["specialist", "clinician", "reviewer", "finance", "management", "administrator"];
const home = ["Work queue", "Assigned cases", "Review queue", "Revenue overview", "Management overview", "Administration overview"];
const tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const report = { widths, roles, tags, views: [], unexpected: [] };
await mkdir(directory, { recursive: false });
const chrome = await chromium.launch({ executablePath: process.env.BEFORE_CARE_BROWSER });

async function observe(context, origin) {
  const page = await context.newPage();
  page.on("request", request => {
    if (new URL(request.url()).origin !== origin) report.unexpected.push("cross-origin request");
  });
  page.on("pageerror", () => report.unexpected.push("uncaught page error"));
  page.on("console", message => {
    if (message.type() === "error" && message.text().includes("Content Security Policy")) {
      report.unexpected.push("content security policy error");
    }
  });
  return page;
}

const heading = (page, text) => page.getByRole("heading", { name: text, exact: true });

async function inspect(page, view, width, capture = true) {
  await page.getByRole("status").filter({ hasText: /^Loading |^Checking local/ }).first().waitFor({state: "hidden"});
  await page.evaluate(() => window.scrollTo(0,0));
  const sizes = await page.evaluate(() => ({
    client: document.documentElement.clientWidth, content: document.documentElement.scrollWidth,
  }));
  const axe = await new AxeBuilder({ page }).withTags(tags).analyze();
  report.views.push({ view, width, ...sizes, violations: axe.violations.map(value => ({
    id: value.id, targets: value.nodes.map(node => node.target),
  })) });
  if (capture) await page.screenshot({ path: join(directory, view + "-" + width + ".png") });
}

async function size(page, width) {
  await page.setViewportSize({ width, height: width < 700 ? 844 : 1000 });
}

async function verifyPublic() {
  const context = await chrome.newContext({ reducedMotion: "reduce" });
  const page = await observe(context, demo);
  for (const width of widths) {
    await size(page, width);
    await page.goto(demo + "/#/queue");
    await heading(page, "Work queue").waitFor();
    for (const [index, role] of roles.entries()) {
      await page.getByRole("combobox", { name: "Demo workspace" }).selectOption(role);
      await heading(page, home[index]).waitFor();
      await inspect(page, "public-" + role, width, [1440, 1024, 390].includes(width));
    }
    for (const [role, routes] of [
      ["clinician", [["Confirmations","confirmations"]]],
      ["reviewer", [["Decisions","decisions"]]],
      ["finance", [["Claims","claims"],["Forecasts","forecasts"],["Calculator","calculator"]]],
      ["management", [["Operations","operations"],["Financial insights","financial-insights"],["Patient access","patient-access"]]],
      ["administrator", [["Users","users"],["Permissions","permissions"],["Policies","policies"],["Audit logs","audit-logs"]]],
    ]) {
      await page.getByRole("combobox", { name: "Demo workspace" }).selectOption(role);
      for (const [name, label] of routes) {
        await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name, exact: true }).click();
        await heading(page, name).waitFor();
        await inspect(page, "public-" + role + "-" + label, width, [1440,1024,390].includes(width));
      }
    }
    await page.getByRole("button", { name: "Reset demo" }).click();
    for (const [route, title, label] of [
      ["case/BC-1024", "Lumbar radiofrequency ablation","case"],
      ["insights", "Insights","insights"], ["methods", "Methods","methods"],
    ]) {
      await page.goto(demo + "/#/" + route);
      await heading(page, title).waitFor();
      await inspect(page, "public-" + label, width, [1440,1024,390].includes(width));
    }
    await page.goto(demo + "/#/case/BC-1024");
    const open = page.getByRole("button", { name: "Review evidence for Qualifying diagnostic records" });
    await open.focus();
    await page.keyboard.press("Enter");
    const drawer = page.getByRole("dialog");
    await drawer.waitFor();
    await inspect(page, "public-evidence", width, [1440,390].includes(width));
    await page.keyboard.press("Escape");
    await drawer.waitFor({ state: "hidden" });
    assert.ok(await open.evaluate(node => node === document.activeElement));
  }
  await context.close();
}

async function verifyWorkbench() {
  for (const [index, role] of roles.entries()) {
    const context = await chrome.newContext({ reducedMotion: "reduce" });
    const page = await observe(context, local);
    const nav = page.getByRole("navigation", { name: "Primary" });
    await page.goto(local + "/local");
    await heading(page, "Sign in").waitFor();
    await page.getByLabel("Username").fill(role);
    await page.getByLabel("Password").fill(credentials[role].password);
    await page.getByRole("button", { name: "Sign in" }).click();
    const title = role === "administrator" ? "Operations overview" : home[index];
    await heading(page, title).waitFor();
    for (const width of widths) {
      await size(page, width);
      await inspect(page, "local-" + role, width, [1440, 1024, 390].includes(width));
    }
    const extra = {
      specialist: ["Requests", "Insights", "Methods"],
      clinician: ["Confirmations", "Methods"],
      reviewer: ["Decisions", "Methods"],
      finance: ["Claims", "Forecasts", "Calculator"],
      management: ["Operations", "Financial insights", "Patient access", "Methods"],
      administrator: ["Users", "Permissions", "Policies", "Audit logs"],
    }[role];
    for (const name of extra) {
      await nav.getByRole("button", { name, exact: true }).click();
      await heading(page, name).waitFor();
      for (const width of [1440,390,320]) {
        await size(page,width);
        await inspect(page, "local-" + role + "-" + name.toLowerCase().replaceAll(" ", "-"), width, width !== 320);
      }
    }
    await page.getByRole("button", { name: "Sign out" }).click();
    await heading(page, "Sign in").waitFor();
    await context.close();
  }
}

try {
  await verifyPublic();
  await verifyWorkbench();
} finally {
  await chrome.close();
  await writeFile(join(directory,"results.json"), JSON.stringify(report,null,2) + "\n", { flag: "wx" });
}
const problems = report.views.filter(view => view.width !== view.client || view.width !== view.content || view.violations.length);
assert.deepEqual(problems, []);
assert.deepEqual(report.unexpected, []);
console.log(`Verified ${report.views.length} responsive views across six public and six authenticated workspaces.`);
