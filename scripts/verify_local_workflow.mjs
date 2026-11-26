import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { expect } from "@playwright/test";
import { chromium } from "playwright";

const origin = process.env.BEFORE_CARE_WORKBENCH_URL || "http://127.0.0.1:4311";
const workspace = process.env.BEFORE_CARE_WORKSPACE;
if (!workspace) throw new Error("Set BEFORE_CARE_WORKSPACE to a fresh isolated demo workspace for the selected loopback port.");
const credentials = JSON.parse(await readFile(workspace + "/sign-in.json", "utf8"));
const directory = process.env.BEFORE_CARE_FHIR_OUT ?? "artifacts/fhir/browser";
const adjudicationDirectory = process.env.BEFORE_CARE_FHIR_OUT
  ? directory + "-adjudication" : "artifacts/fhir/browser-adjudication";
await mkdir(directory, { recursive: true });
const executablePath = process.env.BEFORE_CARE_BROWSER;
const browser = await chromium.launch(executablePath ? { executablePath } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const errors = [];
const external = [];
page.on("pageerror", error => errors.push(error.message));
page.on("request", request => { if (!request.url().startsWith(origin + "/")) external.push(request.url()); });

const button = name => page.getByRole("button", { name, exact: true });
const announcement = text => expect(page.getByRole("status").filter({ hasText: text })).toBeVisible();
const click = async (name, notice) => {
  await button(name).click();
  await announcement(notice);
};
async function checkAxe() {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  assert.deepEqual(result.violations.map(v => v.id), []);
}
async function signIn(user) {
  await page.getByLabel("Username").fill(user);
  await page.getByLabel("Password").fill(credentials[user].password);
  await button("Sign in").click();
  try {
    await page.getByRole("heading", { name: {
      specialist: "Work queue", clinician: "Assigned cases", reviewer: "Review queue", finance: "Revenue overview"
    }[user], exact: true }).waitFor({ timeout: 5000 });
  } catch {
    await page.getByLabel("Password").clear().catch(() => undefined);
    throw new Error("Could not sign in to the isolated workflow workspace.");
  }
}
async function open(number) {
  const name = "Synthetic lumbar case " + number;
  await button(name).click();
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
}
async function signOut() {
  await button("Sign out").click();
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
}
async function confirmEvidence(number) {
  await expect(button("Finish evidence review")).toBeDisabled();
  const supported = page.locator(".local-evidence-list li").filter({ has: page.getByText("Awaiting clinician", { exact: true }) });
  await expect(supported.first()).toBeVisible();
  const dialog = page.getByRole("dialog", { name: "Source evidence" });
  if (number === "01") {
    const first = supported.first().getByRole("button");
    await first.focus();
    await page.keyboard.press("Enter");
    await expect(dialog).toBeVisible();
    for (const width of [1440, 1024, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      await checkAxe();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
      if ([1440, 1024, 390].includes(width)) {
        await page.screenshot({ path: directory + "/clinician-confirmation-" + width + ".png" });
      }
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(first).toBeFocused();
  }
  while (await supported.count()) {
    await supported.first().getByRole("button").click();
    await expect(dialog).toBeVisible();
    await expect(button("Confirm source meaning")).toBeDisabled();
    await dialog.getByRole("checkbox", { name: /I verified that the source supports/ }).check();
    await click("Confirm source meaning", "Source meaning confirmed.");
    await expect(dialog).toBeHidden();
  }
  await click("Finish evidence review", "Evidence review complete.");
}
async function exportBundle(number, outcome, destination = directory) {
  await mkdir(destination, { recursive: true });
  const [download] = await Promise.all([
    page.waitForEvent("download", { timeout: 12_000 }),
    button("Download FHIR R4 bundle").click(),
  ]);
  const file = destination + "/" + number + ".json";
  await download.saveAs(file);
  await announcement("FHIR R4-based, PAS-inspired prototype exported.");
  const bundle = JSON.parse(await readFile(file, "utf8"));
  assert.equal(bundle.entry[0].resource.resourceType, "Claim");
  assert.equal(bundle.entry[0].resource.use, "preauthorization");
  assert.equal(bundle.entry[1].resource.resourceType, "ClaimResponse");
  assert.equal(bundle.entry[1].resource.outcome, outcome);
  return bundle;
}

try {
  await page.goto(origin + "/local");
  const scenarios = [["01", "complete"], ["02", "queued"], ["03", "complete"], ["04", "complete"]];
  const back = () => button(/^← (Work queue|Assigned cases|Review queue)$/).click();
  await signIn("specialist");
  for (const [number] of scenarios) {
    await open(number);
    await click("Resolve coverage", "Coverage checked.");
    await click("Find evidence", "Evidence generated for review.");
    await expect(button("Finish evidence review")).toHaveCount(0);
    if (number === "01") {
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({ path: directory + "/specialist-case-1440.png" });
      await page.locator(".local-evidence-list li").filter({ hasText: "Awaiting clinician" }).first()
        .getByRole("button").click();
      const dialog = page.getByRole("dialog", { name: "Source evidence" });
      await expect(dialog).toContainText("An assigned clinician must verify");
      await expect(button("Confirm source meaning")).toHaveCount(0);
      await dialog.getByRole("button", { name: "Close" }).click();
    }
    await back();
  }
  await signOut();
  await signIn("clinician");
  await button("Confirmations").click();
  await expect(page.getByRole("heading", { name: "Confirmations" })).toBeVisible();
  await expect(page.getByText(/[1-9][0-9]* awaiting · 0 confirmed/).first()).toBeVisible();
  await page.screenshot({ path: directory + "/clinician-pending-1440.png" });
  await button("Assigned cases").click();
  for (const [number] of scenarios) {
    await open(number);
    await confirmEvidence(number);
    await back();
  }
  await button("Confirmations").click();
  await expect(page.getByText(/0 awaiting · [1-9][0-9]* confirmed/).first()).toBeVisible();
  await page.screenshot({ path: directory + "/clinician-completed-1440.png" });
  await signOut();
  await signIn("specialist");
  for (const [number] of scenarios) {
    await open(number);
    await click("Prepare draft", "Draft prepared.");
    await expect(button("Submit to simulated payer")).toHaveCount(0);
    await back();
  }
  await signOut();
  await signIn("reviewer");
  for (const [number] of scenarios) {
    await open(number);
    await click("Approve this draft", "Exact draft approved.");
    await back();
  }
  await expect(page.getByText("No drafts awaiting review")).toBeVisible();
  await button("Decisions").click();
  await expect(page.getByText("Draft approved", { exact: true })).toHaveCount(4);
  await expect(page.getByText("No recorded decisions")).toHaveCount(0);
  await checkAxe();
  await page.screenshot({ path: directory + "/reviewer-decisions-1440.png" });
  await signOut();
  await signIn("specialist");
  let serviceDate, serviceUnits;
  for (const [number, outcome] of scenarios) {
    await open(number);
    if (number === "04") {
      await button("Submit to simulated payer").click();
      await expect(page.getByRole("alert")).toContainText(/receipt|response/i);
      await click("Check existing receipt", "Queried the existing receipt.");
      assert.equal(await button("Submit to simulated payer").count(), 0);
    } else {
      await click("Submit to simulated payer", "Mock payer receipt saved.");
    }
    await exportBundle(number, outcome);
    if (number === "01") {
      await click("Schedule intended date", "Simulated appointment scheduled.");
      await page.getByLabel("Performed side").selectOption("right");
      await click("Record service", "Performed service recorded.");
      serviceDate = (await page.locator(".page-heading p").textContent()).match(/\d{4}-\d{2}-\d{2}/)?.[0];
      serviceUnits = (await page.getByText(/Recorded service ·/).textContent()).match(/(\d+) units/)?.[1];
      assert.ok(serviceDate && serviceUnits);
      await expect(button("Reconcile claim")).toHaveCount(0);
    } else if (number === "02") {
      await expect(page.locator(".page-heading .badge").filter({ hasText: "Pended" })).toBeVisible();
      await click("Revise request", "Returned to drafting.");
    } else if (number === "03") {
      await expect(page.locator(".page-heading .badge").filter({ hasText: "Denied" })).toBeVisible();
      await click("Request reconsideration", "Simulated reconsideration requested.");
      await click("Replay payer decision", "Mock reconsideration decision recorded.");
    }
    await back();
  }
  await open("05");
  await click("Resolve coverage", "Coverage checked.");
  await expect(page.getByText("Manual review required.")).toBeVisible();
  await expect(button("Prepare draft")).toHaveCount(0);
  await expect(button("Submit to simulated payer")).toHaveCount(0);
  await signOut();
  await signIn("finance");
  await button("Claims").click();
  await button("Open claim for Synthetic lumbar case 01").click();
  await page.getByLabel("Billed date").fill(serviceDate);
  await page.getByLabel("Billed units").fill(serviceUnits);
  await page.getByLabel("Billed side").selectOption("left");
  await button("Reconcile claim").click();
  await expect(page.getByRole("alert")).toContainText("Claim mismatch · Laterality");
  await expect(button("Submit claim")).toHaveCount(0);
  await page.getByLabel("Billed side").selectOption("right");
  await click("Reconcile claim", "Claim reconciled.");
  await click("Submit claim", "Simulated claim submitted.");
  await click("Post adjudication", "Simulated adjudication posted.");
  await button("← Claims").click();
  await expect(page.getByText("Adjudicated", { exact: true })).toBeVisible();
  await checkAxe();
  await button("Open claim for Synthetic lumbar case 01").click();
  await expect(page.getByText("Patient responsibility", { exact: true })).toBeVisible();
  await checkAxe();
  await page.screenshot({ path: directory + "/finance-claim.png" });
  await signOut();
  await signIn("specialist");
  await open("01");
  const posted = await exportBundle("01", "complete", adjudicationDirectory);
  assert.ok(posted.entry.some(entry => entry.resource.resourceType === "ExplanationOfBenefit"));
  assert.ok(posted.entry.some(entry => entry.resource.resourceType === "AuditEvent"));
  await page.screenshot({ path: directory + "/adjudicated.png" });
  await signOut();
  assert.deepEqual(external, []);
  assert.deepEqual(errors, []);
  console.log("Verified four workflows, clinician meaning confirmations, exact approval, keyboard interaction, mismatch recovery, FHIR downloads and selected axe checks.");
} catch (error) {
  await page.screenshot({ path: directory + "/failure.png" });
  throw error;
} finally {
  await context.close();
  await browser.close();
}
