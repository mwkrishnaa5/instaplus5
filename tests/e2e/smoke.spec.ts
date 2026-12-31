import { test, expect } from "@playwright/test";

test("public landing and navigation load", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveTitle(/InstaStoryGo/i);
  await expect(page.locator("body")).toContainText(/profile|Instagram/i);
});

test("mobile signup and navigation load", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/signup?role=brand");
  await expect(page.getByRole("heading", { name: /create your account/i })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Email", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /create account/i })).toBeVisible();
});

test("creator signup, workspace load, and CSRF logout", async ({ page }) => {
  const suffix = Date.now();
  const email = `browser-${suffix}@example.com`;

  await page.goto("/signup?role=creator");
  await page.getByRole("textbox", { name: "Name", exact: true }).fill("Browser Creator");
  await page.getByLabel(/Email/i).fill(email);
  await page.getByLabel(/Password/i).fill("password123");
  await page.getByRole("checkbox", { name: /agree to the Terms/i }).check();
  await page.getByRole("checkbox", { name: /agree to the Privacy/i }).check();
  await page.locator('button[type="submit"]').first().click();

  await expect(page).toHaveURL(/\/app(?:\/)?/);
  await expect(page.locator("body")).toContainText(/creator|profile|dashboard/i);

  await page.getByRole("button", { name: /log out/i }).first().click();
  await expect(page).toHaveURL(/\/(?:$|\?)/);
});
