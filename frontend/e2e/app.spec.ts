import { expect, test } from "@playwright/test";

test("login and core workspace navigation are usable", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in to DEVFORGE" })).toBeVisible();
  await page.getByLabel("Password").fill("DEVFORGE-LOCAL-TEST-ONLY-20261206-32CHAR");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Build with control." })).toBeVisible();
  await expect(page.getByText("OpenHands worker is unavailable")).toBeVisible();

  await page.getByRole("button", { name: "Workspaces" }).click();
  await expect(page.getByRole("heading", { name: "Workspaces", exact: true })).toBeVisible();
  const workspaceName = `Agency Demo ${Date.now()}`;
  await page.getByLabel("Workspace name").fill(workspaceName);
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page.getByRole("heading", { name: workspaceName, exact: true }).first()).toBeVisible();

  await page.getByRole("button", { name: "New task" }).first().click();
  await expect(page.getByRole("heading", { name: "Describe the work." })).toBeVisible();
  await expect(page.getByRole("button", { name: "Submit task" })).toBeDisabled();

  await page.getByRole("button", { name: "GitHub" }).click();
  await expect(page.getByRole("heading", { name: "GitHub", exact: true })).toBeVisible();
  await expect(page.getByText("Read-only integration")).toBeVisible();

  const viewport = page.viewportSize();
  expect(viewport).not.toBeNull();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await page.screenshot({
    path: `test-results/devforge-${test.info().project.name}.png`,
    fullPage: true,
  });
});
