import { mkdir, readFile } from "node:fs/promises";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const directory = "artifacts/release/demo";
const origin = "http://127.0.0.1:4173";
const workload = [
  ["queue", 12],
  ["filter", 7],
  ["case", 9],
  ["source", 13],
  ["note", 8],
  ["diary", 9],
  ["review-diary", 10],
  ["draft", 7],
  ["approval", 8],
  ["receipt", 11],
  ["mismatch", 12],
  ["reconcile", 9],
  ["insights", 11],
  ["scenario", 10],
  ["research", 14],
  ["methods", 13],
  ["reset", 7],
];

await mkdir(directory, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.BEFORE_CARE_BROWSER || undefined,
});
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  recordVideo: { dir: directory, size: { width: 1280, height: 800 } },
});
const page = await context.newPage();
const video = page.video();
const delay = (seconds) => new Promise(resolve => setTimeout(resolve, seconds * 1000));
const button = (name) => page.getByRole("button", { name, exact: true });
const openCase = async (id) => {
  await page.getByRole("link", { name: `Open case ${id}` }).click();
  await page.locator(".case-meta").waitFor();
};
const review = () => button("Review evidence for Qualifying diagnostic records").click();
const mark = () => button("Continue replay").click();
const choose = role => page.getByRole("combobox", { name: "Demo workspace" }).selectOption(role);
const external = [];
page.on("request", request => {
  if (new URL(request.url()).origin !== origin) external.push(request.url());
});

const actions = {
  queue: () => page.goto(origin + "/#/queue"),
  filter: () => button("Evidence review").click(),
  case: () => openCase("BC-1024"),
  source: review,
  note: () => page.getByText("View source note", { exact: true }).click(),
  diary: async () => {
    await mark();
    await button("Attach existing diary").click();
  },
  "review-diary": review,
  draft: async () => {
    await mark();
    await choose("clinician");
    await review();
    await page.getByRole("checkbox", { name: /I verified that the source supports/ }).check();
    await button("Confirm source meaning").click();
    await choose("specialist");
    await button("Prepare draft").click();
  },
  approval: async () => {
    await choose("reviewer");
    await button("Approve draft").click();
    await choose("specialist");
  },
  receipt: async () => {
    await button("Submit to demo payer").click();
    await page.getByText(/^DEMO-AUTH-/).waitFor();
  },
  mismatch: async () => {
    await page.goto(origin + "/#/case/BC-1036");
    await choose("finance");
    await button("Check reconciliation").click();
    await page.getByText(/Billed units differ/).waitFor();
  },
  reconcile: async () => {
    await page.getByRole("spinbutton", { name: "Billed units" }).fill("1");
    await button("Check reconciliation").click();
    await button("Submit demo claim").click();
  },
  insights: async () => {
    await choose("specialist");
    await page.getByRole("link", { name: "Insights", exact: true }).click();
  },
  scenario: () => page.getByLabel("Authorization paths").selectOption("scenario"),
  research: () => page.getByRole("region", { name: "Research findings" }).scrollIntoViewIfNeeded(),
  methods: async () => {
    await page.getByRole("link", { name: "Study methods" }).click();
    await page.getByText("Policy transfer", { exact: true }).click();
    await page.getByText(/separate 18-case/).scrollIntoViewIfNeeded();
  },
  reset: async () => {
    await button("Reset demo").click();
    await page.getByRole("heading", { name: "Work queue", exact: true }).waitFor();
  },
};

try {
  for (const [name, seconds] of workload) {
    await actions[name]();
    console.log(name);
    await delay(seconds);
  }
  assert.deepEqual(external, []);
  assert.ok(video);
  await context.close();
  await video.saveAs(directory + "/before-care-demo.webm");
  await video.delete();
} finally {
  await context.close();
  await browser.close();
}
const recorded = await readFile(directory + "/before-care-demo.webm");
assert.ok(recorded.length > 100_000 && recorded.subarray(0, 4).toString("hex") === "1a45dfa3");
console.log(`Verified WebM container and retained ${recorded.length} bytes.`);
