import { test, expect } from "@playwright/test";

test.beforeEach(async ({ context }) => {
  // No live backend, GitHub, model or other external request is allowed in UI tests.
  await context.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (
      ["127.0.0.1", "localhost"].includes(url.hostname) &&
      url.port === "5173" &&
      !url.pathname.startsWith("/api/")
    )
      return route.continue();
    return route.abort();
  });
});

test("offline manual review progresses to validated findings", async ({
  page,
}) => {
  await page.goto("/?demo=1");
  await expect(
    page.getByRole("heading", { name: "Review activity" }),
  ).toBeVisible();
  await expect(page.getByText(/all reviews are simulated/)).toBeVisible();
  await page.getByRole("link", { name: "Repositories", exact: true }).click();
  await page.getByRole("link", { name: "octocat / review-playground" }).click();
  await page.getByRole("button", { name: "Review PR", exact: true }).click();
  await expect(
    page.getByText("completed", { exact: true }).first(),
  ).toBeVisible({ timeout: 15000 });
  await expect(
    page.getByRole("heading", { name: "Empty input causes division by zero" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "helpful", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "helpful", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.screenshot({
    path: "test-results/review-desktop.png",
    fullPage: true,
  });
});

test("mobile findings filters and repository settings work offline", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/reviews/demo-review?demo=1");
  await page
    .getByRole("combobox", { name: "Severity" })
    .selectOption("critical");
  await expect(page.getByText("No matching findings")).toBeVisible();
  await page.getByRole("combobox", { name: "Severity" }).selectOption("all");
  await page.screenshot({
    path: "test-results/review-mobile.png",
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.goto("/repositories/demo-repo/settings?demo=1");
  await page.getByRole("checkbox", { name: /Automatic reviews/ }).check();
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Saved successfully.")).toBeVisible();
});
