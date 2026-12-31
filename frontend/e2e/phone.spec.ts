import { expect, test } from "@playwright/test";
import { addDemo, register } from "./helpers";

test("pages fit on a phone", async ({ page }) => {
  await page.goto("/");
  const fits = async () => expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  await fits();
  const { workspace } = await register(page);
  await addDemo(page);
  await fits();
  await page.getByRole("button", { name: "Open the menu" }).click();
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Explore" }).click();
  await expect(page.getByText("Calculated from all 5,416 rows.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Open the menu" })).toBeVisible();
  for (const path of ["", "/datasets", "/explore", "/charts/new", "/assistant", "/reports/new", "/settings", "/account"]) {
    await page.goto(workspace + path);
    await page.waitForLoadState("networkidle");
    await fits();
  }
});
