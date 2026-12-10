import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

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

  await page.getByRole("button", { name: "Overview" }).click();
  await expect(page.getByRole("heading", { name: "Build with control." })).toBeVisible();
  const viewport = page.viewportSize();
  const projectName = test.info().project.name;
  if (projectName === "desktop") {
    await page.screenshot({ path: "../artifacts/ui/phase1-dashboard-desktop.png", fullPage: true });
  } else if (projectName === "tablet") {
    await page.screenshot({ path: "../artifacts/ui/phase2-tablet.png", fullPage: true });
  } else if (projectName === "mobile") {
    await page.screenshot({ path: "../artifacts/ui/phase2-mobile.png", fullPage: true });
  }
  expect(viewport).not.toBeNull();
  if (viewport!.width <= 680) {
    await expect(page.getByRole("button", { name: "Workspaces" })).toHaveCSS("font-size", "12px");
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  await page.screenshot({
    path: `test-results/devforge-${test.info().project.name}.png`,
    fullPage: true,
  });
});

test("every protected page renders and unknown routes are handled", async ({ page }) => {
    await page.goto("/");
    await page.getByLabel("Password").fill("DEVFORGE-LOCAL-TEST-ONLY-20261206-32CHAR");
    await page.getByRole("button", { name: "Sign in" }).click();

    const pages = [
      ["Workspaces", "Workspaces"],
      ["Projects", "Projects"],
      ["New task", "Describe the work."],
      ["Task history", "Task history"],
      ["Investigations", "Investigations"],
      ["AI Agents", "AI Agents"],
      ["Artifacts", "Artifacts"],
      ["Approvals", "Approvals"],
      ["Code Changes", "Code Changes"],
      ["Verification", "Verification Results"],
      ["GitHub", "GitHub"],
      ["Settings", "Settings"],
    ] as const;

    for (const [navigationLabel, heading] of pages) {
      await page.getByRole("button", { name: navigationLabel }).first().click();
      await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
      if (test.info().project.name === "desktop") {
        const screenshotName = ({
          Workspaces: "phase2-workspaces",
          Projects: "phase2-projects",
          "New task": "phase2-task",
          Approvals: "phase2-approvals",
        } as Record<string, string>)[navigationLabel];
        if (screenshotName) {
          await page.screenshot({ path: `../artifacts/ui/${screenshotName}.png`, fullPage: true });
        }
      }
    }

    await page.getByRole("button", { name: "Overview" }).click();
    if (test.info().project.name === "desktop") {
      await page.screenshot({ path: "../artifacts/ui/phase2-dashboard-desktop.png", fullPage: true });
    }
    await page.goto("/does-not-exist");
    await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
    await page.getByRole("button", { name: "Return to overview" }).click();
    await expect(page.getByRole("heading", { name: "Build with control." })).toBeVisible();
});

test("automated accessibility scan finds no critical or serious violations", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/");
  let scan = await new AxeBuilder({ page }).exclude("vite-error-overlay").analyze();
  expect(scan.violations.filter((violation) =>
    violation.impact === "critical" || violation.impact === "serious",
  )).toEqual([]);

  await page.getByLabel("Password").fill("incorrect-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("Invalid password");
  scan = await new AxeBuilder({ page }).exclude("vite-error-overlay").analyze();
  expect(scan.violations.filter((violation) =>
    violation.impact === "critical" || violation.impact === "serious",
  )).toEqual([]);

  await page.getByLabel("Password").fill("DEVFORGE-LOCAL-TEST-ONLY-20261206-32CHAR");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Build with control." })).toBeVisible();

  for (const label of [
    "Overview",
    "Workspaces",
    "Projects",
    "New task",
    "Task history",
    "Investigations",
    "AI Agents",
    "Artifacts",
    "Approvals",
    "Code Changes",
    "Verification",
    "GitHub",
    "Settings",
  ]) {
    await page.getByRole("button", { name: label }).first().click();
    scan = await new AxeBuilder({ page }).exclude("vite-error-overlay").analyze();
    expect(
      scan.violations.filter((violation) =>
        violation.impact === "critical" || violation.impact === "serious",
      ),
      `${label} accessibility violations`,
    ).toEqual([]);
  }
});

test("keyboard-only login and route navigation remain usable", async ({ page }) => {
  await page.goto("/");
  for (let index = 0; index < 10; index += 1) {
    await page.keyboard.press("Tab");
    if (await page.getByLabel("Password").evaluate((element) =>
      element === document.activeElement,
    )) break;
  }
  await expect(page.getByLabel("Password")).toBeFocused();
  await page.keyboard.type("DEVFORGE-LOCAL-TEST-ONLY-20261206-32CHAR");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Build with control." })).toBeVisible();

  await page.keyboard.press("Tab");
  for (let index = 0; index < 30; index += 1) {
    if (await page.getByRole("button", { name: "Workspaces" }).evaluate((element) =>
      element === document.activeElement,
    )) break;
    await page.keyboard.press("Tab");
  }
  await expect(page.getByRole("button", { name: "Workspaces" })).toBeFocused();
  const outline = await page.getByRole("button", { name: "Workspaces" }).evaluate((element) =>
    getComputedStyle(element).outlineStyle,
  );
  expect(["solid", "auto", "dashed", "dotted"]).toContain(outline);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Workspaces", exact: true })).toBeVisible();

  for (const label of [
    "Overview",
    "Projects",
    "New task",
    "Task history",
    "Investigations",
    "AI Agents",
    "Artifacts",
    "Approvals",
    "Code Changes",
    "Verification",
    "GitHub",
    "Settings",
  ]) {
    for (let index = 0; index < 80; index += 1) {
      if (await page.getByRole("button", { name: label }).first().evaluate((element) =>
        element === document.activeElement,
      )) break;
      await page.keyboard.press("Tab");
    }
    await expect(page.getByRole("button", { name: label }).first()).toBeFocused();
    await page.keyboard.press("Enter");
  }
});
