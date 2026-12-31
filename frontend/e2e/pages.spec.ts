import { expect, test } from "@playwright/test";
import { addDemo, expectAccessible, register } from "./helpers";

test("public pages and datasets work with assistive technology", async ({ page }) => {
  for (const path of ["/", "/login", "/register"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expectAccessible(page);
  }
  const { workspace } = await register(page);
  await expectAccessible(page);
  await addDemo(page);
  for (const tab of ["Rows", "Columns", "Import settings"]) {
    await page.getByRole("tab", { name: tab }).click();
    await expectAccessible(page);
  }
  await page.goto(`${workspace}/datasets?upload=1`);
  await expect(page.getByRole("dialog", { name: "Upload files" })).toBeVisible();
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

const PAGES = [
  [
    ["", "Total Revenue, Dec 2025"],
    ["/datasets", "Demo data"],
    ["/explore", "Calculated from all 5,416 rows."],
    ["/charts", "No saved charts yet"],
    ["/charts/new", "Kind of chart"],
    ["/dashboards", "No dashboards yet"],
  ],
  [
    ["/assistant", "Questions that fit this dataset"],
    ["/reports", "No reports yet"],
    ["/reports/new", "Compare by (up to 3)"],
    ["/settings", "Activity"],
    ["/account", "Signed-in devices"],
    ["/nothing-here", "There is no page at this address"],
  ],
] as const;
PAGES.forEach((pages, part) =>
  test(`workspace pages work with assistive technology, part ${part + 1}`, async ({ page }) => {
    const { workspace } = await register(page);
    await addDemo(page);
    for (const [path, ready] of pages) {
      await page.goto(workspace + path);
      await expect(page.getByText(ready).first()).toBeVisible();
      await expectAccessible(page);
    }
  }),
);

test("text from a file is never run as code", async ({ page }) => {
  const { workspace } = await register(page);
  let ran = false;
  page.on("dialog", (dialog) => {
    ran = true;
    void dialog.dismiss();
  });
  const evil = `<img src=x onerror=alert(1)>`;
  await page.goto(`${workspace}/datasets?upload=1`);
  await page.getByLabel("Choose files").setInputFiles({ name: `${evil}.csv`, mimeType: "text/csv", buffer: Buffer.from(`"${evil}",amount\n"${evil}",5\n"<script>alert(2)</script>",7\n`) });
  await expect(page.getByRole("cell", { name: "<script>alert(2)</script>" })).toBeVisible();
  await page.getByRole("link", { name: "Create chart" }).click();
  await page.getByLabel("Kind of chart").selectOption("bar");
  await expect(page.getByRole("button", { name: "Show as table" })).toBeVisible();
  expect(ran).toBe(false);
});
