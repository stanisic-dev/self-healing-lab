const { test, expect } = require("@playwright/test");

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("body[data-ready='1']")).toHaveCount(1);
});

test("shows the session summary and the timeline", async ({ page }) => {
  await expect(page.locator(".kpi")).toHaveCount(5);
  await expect(page.locator(".fmark").first()).toBeVisible();
  expect(await page.locator(".seg").count()).toBeGreaterThan(5);
  await expect(page.locator(".light")).toHaveCount(7);
});

test("seeking shows the operator's decisions up to that moment", async ({ page }) => {
  const before = await page.locator("#feed li").count();
  await page.locator("#scrub").fill("600");
  await expect(page.locator("#feed li.ok").first()).toBeVisible();
  expect(await page.locator("#feed li").count()).toBeGreaterThan(before);
});

test("plays and pauses", async ({ page }) => {
  await page.locator("#play").click();
  await expect(page.locator("#play-label")).toHaveText("Pause");
  await page.waitForTimeout(800);
  expect(await page.locator("#clock").textContent()).not.toBe("0:00");
  await page.locator("#play").click();
  await expect(page.locator("#play-label")).toHaveText("Play");
});

test("postmortems open from the tabs", async ({ page }) => {
  const tabs = page.locator("#pm-tabs button");
  await tabs.nth(1).click();
  await expect(page.locator("#pm h2", { hasText: "Timeline" })).toBeVisible();
  await expect(tabs.nth(1)).toHaveClass(/on/);
});

test("theme toggles and the page never scrolls sideways", async ({ page }) => {
  await page.locator("#theme").click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", /light|dark/);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
