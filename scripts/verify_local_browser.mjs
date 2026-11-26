import { mkdir, readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { chromium } from "playwright";

const origin = process.env.BEFORE_CARE_WORKBENCH_URL ?? "http://127.0.0.1:4310";
const credentials = JSON.parse(await readFile(`${process.env.BEFORE_CARE_WORKSPACE ?? ".local/workbench-v1"}/sign-in.json`, "utf8"));
const executablePath = process.env.BEFORE_CARE_BROWSER;
const directory = process.env.BEFORE_CARE_CAPTURE ?? "artifacts/workbench";
await mkdir(directory, { recursive: true });
const browser = await chromium.launch(executablePath ? { executablePath } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const external = [];
const errors = [];
page.on("request", (request) => { if (!request.url().startsWith(origin + "/")) external.push(request.url()); });
page.on("pageerror", (error) => errors.push(error.message));
page.on("console", (entry) => {
  if (entry.type() === "error" && entry.text().includes("Content Security Policy")) errors.push(entry.text());
});
const screenshot = (name) => page.screenshot({ path: `${directory}/${name}.png` });

async function checkAxe(name) {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  if (result.violations.length) {
    throw new Error(`${name} accessibility violations: ${result.violations.map((v) => v.id).join(", ")}`);
  }
}

try {
  await page.goto(origin + "/local");
  await page.getByRole("heading", { name: "Sign in" }).waitFor();
  await screenshot("sign-in-1440");
  await checkAxe("Sign in");
  await page.getByLabel("Username").fill("specialist");
  await page.getByLabel("Password").fill(credentials.specialist.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  const first = page.getByRole("button", { name: "Synthetic lumbar case 01" });
  await first.waitFor();
  await screenshot("queue-1440");
  await first.click();
  await page.getByRole("heading", { name: "Synthetic lumbar case 01" }).waitFor();
  await page.getByRole("heading", { name: "Case activity" }).waitFor();
  await screenshot("case-1440");
  await checkAxe("Case workspace");
  await page.getByRole("button", { name: "Insights" }).click();
  await page.getByLabel("Reporting source").locator("option").nth(3).waitFor({ state: "attached" });
  await page.getByLabel("Reporting source").selectOption("3");
  await page.getByText("Authorization or referral absent").waitFor();
  const research = page.getByRole("region", { name: "Research findings" });
  await research.getByRole("meter", { name: "1,590 per group" }).waitFor();
  await screenshot("insights-1440");
  await research.getByRole("button", { name: "Study methods" }).click();
  await page.getByRole("heading", { name: "Methods", exact: true }).waitFor();
  await page.getByText("Policy transfer", { exact: true }).focus();
  await page.keyboard.press("Enter");
  await page.getByText(/separate 18-case/).waitFor();
  await checkAxe("Local methods");
  await screenshot("methods-1440");
  await page.getByRole("button", { name: "Insights" }).click();
  await research.waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  if (await page.evaluate(() => document.documentElement.scrollWidth) !== 390) {
    throw new Error("Mobile insights extends beyond the viewport");
  }
  await screenshot("insights-390");
  await page.getByRole("button", { name: "Work queue" }).click();
  await first.waitFor();
  await checkAxe("Mobile work queue");
  await screenshot("queue-390");
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("heading", { name: "Sign in" }).waitFor();
  if (external.length || errors.length) throw new Error("Unexpected browser events in the local workbench");
  console.log("Verified authenticated routes, sign-out, selected axe checks and zero cross-origin requests.");
} finally {
  await context.close();
  await browser.close();
}
