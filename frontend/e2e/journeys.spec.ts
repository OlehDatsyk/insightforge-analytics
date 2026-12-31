import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { addDemo, PASSWORD, register, SAMPLES, upload } from "./helpers";

test("from a CSV file to a chart, a dashboard and a report", async ({ page }) => {
  const { workspace, problems } = await register(page);
  await upload(page, workspace, `${SAMPLES}/demo-retail-sales.csv`);
  await expect(page.getByText("5,416 rows")).toBeVisible();

  // Rows: sorting and filtering
  await page.getByRole("button", { name: "Revenue" }).click();
  await page.getByRole("button", { name: "Revenue" }).click();
  await expect(page.getByRole("columnheader", { name: "Revenue" })).toHaveAttribute("aria-sort", "descending");
  await expect(page.getByRole("row").nth(1)).toContainText("1,716");
  await page.getByRole("button", { name: "Filters" }).click();
  await page.getByRole("button", { name: "Add filter" }).click();
  await page.getByLabel("Column to filter").selectOption("Region");
  await page.getByRole("checkbox", { name: "West" }).check();
  await expect(page.getByText("1,836 rows match the filters")).toBeVisible();

  // Analysis, saved as a chart
  await page.getByRole("link", { name: "Analyse" }).click();
  await page.getByLabel("Analysis", { exact: true }).selectOption("compare_groups");
  await page.getByRole("button", { name: "Run analysis" }).click();
  await expect(page.getByText("West is first with 161,072.09. East is last with 86,183.37.")).toBeVisible();
  await page.getByRole("button", { name: "Save as chart" }).click();
  await page.getByLabel("Name").fill("Revenue by region");
  await page.getByRole("button", { name: "Show as table" }).click();
  await expect(page.getByRole("cell", { name: "161,072.09" })).toBeVisible();
  await page.getByRole("button", { name: "Save chart" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Revenue by region" })).toBeVisible();

  // The CSV has the values of the chart
  const csv = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download the values as CSV" }).click();
  expect(readFileSync(await (await csv).path(), "utf8")).toContain("West,161072.09");

  // Another kind of chart, then onto a new dashboard
  await page.getByLabel("Kind of chart").selectOption("pie");
  await expect(page.getByText("32.5%")).toBeVisible();
  await page.getByLabel("Kind of chart").selectOption("bar");
  await page.getByRole("button", { name: "Add to dashboard" }).click();
  await page.getByLabel("Name of the new dashboard").fill("Sales");
  await page.getByRole("button", { name: "Add chart" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Sales" })).toBeVisible();
  await expect(page.getByRole("article", { name: "Revenue by region" })).toBeVisible();

  // Dashboard filters change the values, and the export has the filtered values
  await page.getByLabel("From").fill("2025-01-01");
  await page.getByLabel("To", { exact: true }).fill("2025-12-31");
  await page.getByRole("button", { name: "Show as table" }).click();
  const west = page.getByRole("row", { name: /^West/ });
  await expect(west).not.toContainText("161,072.09");
  const shown = (await west.getByRole("cell").nth(1).innerText()).replaceAll(",", "");
  const filtered = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download the values as CSV" }).click();
  expect(readFileSync(await (await filtered).path(), "utf8")).toContain(`West,${Number(shown)}`);

  // Report as PDF
  await page.goto(`${workspace}/reports/new`);
  await page.getByLabel("Name").fill("Year report");
  await page.getByLabel("Revenue by region").check();
  await page.getByRole("button", { name: "Create report" }).click();
  await expect(page.getByRole("heading", { name: "Executive summary" })).toBeVisible();
  await expect(page.getByText("495,368.70").first()).toBeVisible();
  const pdf = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download PDF" }).click();
  const file = await pdf;
  expect(file.suggestedFilename()).toBe("Year report.pdf");
  expect(readFileSync(await file.path()).subarray(0, 5).toString()).toBe("%PDF-");

  // Everything is still there after loading the page again
  await page.goto(workspace);
  for (const name of ["Sales", "Year report", "demo-retail-sales"]) await expect(page.getByRole("link", { name: new RegExp(`^${name}`) }).first()).toBeVisible();
  expect(problems).toEqual([]);
});

test("an Excel workbook: switch the sheet and correct a type", async ({ page }) => {
  const { workspace, problems } = await register(page);
  await upload(page, workspace, `${SAMPLES}/demo-retail-sales-2025.xlsx`);
  await expect(page.getByText("The workbook has 2 sheets.")).toBeVisible();
  await page.getByRole("tab", { name: "Import settings" }).click();
  await page.getByLabel("Type of Order ID").selectOption("text");
  await page.getByRole("button", { name: "Save and read again" }).click();
  await page.getByRole("tab", { name: "Columns" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Order ID" })).toContainText("Text");
  await page.getByRole("tab", { name: "Import settings" }).click();
  await page.getByLabel("Sheet").selectOption("About");
  await page.getByRole("button", { name: "Save and read again" }).click();
  await expect(page.getByRole("button", { name: "Revenue" })).toHaveCount(0);
  expect(problems).toEqual([]);
});

test("files that cannot be used are explained", async ({ page }) => {
  const { workspace } = await register(page);
  await upload(page, workspace, { name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
  await expect(page.getByText("This file type is not supported. Use CSV, XLSX or XLS.")).toBeVisible();
  await upload(page, workspace, { name: "broken.xlsx", mimeType: "application/octet-stream", buffer: Buffer.from("not a workbook") });
  await expect(page.getByText("The file is not a valid XLSX workbook. It may be damaged or have a wrong name.")).toBeVisible();
  // This one is only found out while the file is read.
  await upload(page, workspace, { name: "empty.csv", mimeType: "text/csv", buffer: Buffer.from("name,amount\n") });
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByText("Failed", { exact: true })).toBeVisible();
  // The page can still be used: the broken dataset is deleted.
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await page.getByRole("button", { name: "Delete dataset" }).click();
  await expect(page.getByRole("heading", { name: "No datasets yet" })).toBeVisible();
});

test("the assistant answers without an AI provider", async ({ page }) => {
  const { workspace, problems } = await register(page);
  await addDemo(page);
  await page.getByRole("link", { name: "Ask" }).click();
  await page.getByRole("textbox", { name: "Question" }).fill("Why did revenue decrease in July 2025?");
  await page.keyboard.press("Enter");
  await expect(page.getByText(/Jul 2025.* lower than in Jun 2025/).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Verified results" })).toBeVisible();
  await expect(page.getByText("Answered by the built-in analyst, without AI.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Possible interpretations" })).toHaveCount(0);
  const address = page.url();
  await page.getByRole("textbox", { name: "Question" }).fill("What is the meaning of life?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("I could not match this question");
  await page.goto(`${workspace}/assistant`);
  await page.getByRole("link", { name: /Why did revenue decrease/ }).click();
  expect(page.url()).toBe(address);
  expect(problems.filter((text) => !text.includes("422"))).toEqual([]);
});

test("arranging a dashboard with the mouse and with buttons", async ({ page }) => {
  const { workspace, problems } = await register(page);
  await addDemo(page);
  for (const [type, name] of [["bar", "First"], ["line", "Second"]] as const) {
    await page.goto(`${workspace}/charts/new`);
    await page.getByLabel("Kind of chart").selectOption(type);
    await page.getByLabel("Name").fill(name);
    await page.getByRole("button", { name: "Save chart" }).click();
    await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
  }
  await page.goto(`${workspace}/dashboards`);
  await page.getByRole("button", { name: "Create dashboard" }).first().click();
  await page.getByLabel("Name").fill("Board");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await page.getByRole("button", { name: "Add charts" }).first().click();
  await page.getByRole("checkbox", { name: /^First/ }).check();
  await page.getByRole("checkbox", { name: /^Second/ }).check();
  await page.getByRole("button", { name: "Add 2" }).click();
  const first = page.getByRole("article", { name: "First" });
  const second = page.getByRole("article", { name: "Second" });
  const at = async (which: typeof first) => (await which.boundingBox())!;
  await expect(first).toBeVisible();
  expect((await at(second)).x).toBeGreaterThan((await at(first)).x);

  // Mouse: drag the first chart below the second, then make it wider
  const handle = (await first.locator(".drag-handle").boundingBox())!;
  await page.mouse.move(handle.x + 8, handle.y + 8);
  await page.mouse.down();
  await page.mouse.move(handle.x + 640, handle.y + 420, { steps: 15 });
  await page.mouse.up();
  await expect.poll(async () => (await at(first)).y > (await at(second)).y).toBe(true);
  const before = await at(first);

  // Keyboard: the same with buttons
  await page.getByRole("button", { name: "Move or resize First with buttons" }).click();
  await page.getByRole("button", { name: "Make narrower" }).press("Enter");
  await expect.poll(async () => (await at(first)).width).toBeLessThan(before.width - 40);
  await page.getByRole("button", { name: "Save dashboard" }).click();
  await expect(page.getByRole("button", { name: "Edit", exact: true })).toBeVisible();
  const saved = await at(first);
  await page.reload();
  await expect(first).toBeVisible();
  await expect.poll(async () => Math.round((await at(first)).width)).toBe(Math.round(saved.width));
  expect((await at(first)).y).toBeGreaterThan((await at(second)).y);

  await page.getByRole("button", { name: "Duplicate" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Board (copy)" })).toBeVisible();
  await expect(first).toBeVisible();
  expect(problems).toEqual([]);
});

test("invitations, roles and separate workspaces", async ({ page, browser }) => {
  const { workspace } = await register(page, "Olga Owner");
  await addDemo(page);
  const dataset = new URL(page.url()).pathname;
  await page.goto(`${workspace}/settings`);
  await page.getByLabel("Role", { exact: true }).selectOption("viewer");
  await page.getByRole("button", { name: "Create invitation link" }).click();
  const link = await page.getByLabel("Invitation link").inputValue();

  const context = await browser.newContext();
  const guest = await context.newPage();
  await register(guest, "Vik Viewer");
  await guest.goto(dataset);
  await expect(guest.getByRole("heading", { name: "There is no page at this address" })).toBeVisible();
  await guest.goto(link);
  await guest.getByRole("button", { name: "Join workspace" }).click();
  await expect(guest.getByLabel("Workspace", { exact: true })).toBeVisible();
  await guest.goto(dataset);
  await expect(guest.getByText("5,416 rows")).toBeVisible();
  await expect(guest.getByRole("button", { name: "Delete" })).toHaveCount(0);
  await expect(guest.getByRole("link", { name: "Create chart" })).toHaveCount(0);
  await guest.goto(link);
  await expect(guest.getByRole("alert")).toBeVisible();
  await context.close();
});

test("signing out, in again and changing the password", async ({ page }) => {
  const { email, workspace } = await register(page);
  await page.goto(`${workspace}/account`);
  await page.getByLabel("Current password").fill("a wrong password");
  await page.getByLabel("New password").fill("another long password");
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByText("The current password is wrong.")).toBeVisible();
  await page.getByLabel("Current password").fill(PASSWORD);
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByText("The password was changed.")).toBeVisible();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.goto(`${workspace}/datasets`);
  await expect(page).toHaveURL(/\/login\?next=/);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await page.getByLabel("Password").fill("another long password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(new RegExp(`${workspace}/datasets`));
});
