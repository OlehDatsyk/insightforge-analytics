import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

export const PASSWORD = "four random words here";
export const SAMPLES = "../sample-data";
let next = 0;

/** Creates an account and collects everything that must not happen in the background. */
export async function register(page: Page, name = "Mara Test") {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => message.type() === "error" && problems.push(message.text()));
  const email = `e2e-${Date.now()}-${process.pid}-${next++}@example.com`;
  await page.goto("/register");
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: `Welcome, ${name}` })).toBeVisible();
  return { email, problems, workspace: new URL(page.url()).pathname };
}

export async function addDemo(page: Page) {
  await page.getByRole("button", { name: "Add the demo dataset" }).click();
  await expect(page.getByText("5,416 rows")).toBeVisible();
}

export async function upload(page: Page, workspace: string, files: string | string[] | { name: string; mimeType: string; buffer: Buffer }) {
  await page.goto(`${workspace}/datasets?upload=1`);
  await page.getByLabel("Choose files").setInputFiles(files);
}

export async function expectAccessible(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]);
}
