import { test, expect } from "@playwright/test";

test.describe("Synapse Knowledge Graph", () => {
  test("should render knowledge graph page", async ({ page }) => {
    await page.goto("/synapse/knowledge");
    await expect(page.locator("h1")).toContainText("Knowledge Graph");
    await expect(
      page.locator("text=No entities found").or(page.locator("[class*='card']")),
    ).toBeVisible();
  });

  test("should have list and graph view tabs", async ({ page }) => {
    await page.goto("/synapse/knowledge");
    await expect(page.getByRole("tab", { name: /list/i })).toBeVisible();
    await expect(page.getByRole("tab", { name: /graph/i })).toBeVisible();
  });
});

test.describe("Synapse Decisions", () => {
  test("should render decisions page", async ({ page }) => {
    await page.goto("/synapse/decisions");
    await expect(page.locator("h1")).toContainText("Decisions");
  });

  test("should have new decision button", async ({ page }) => {
    await page.goto("/synapse/decisions");
    await expect(page.getByRole("link", { name: /new decision/i })).toBeVisible();
  });
});

test.describe("Synapse Conflicts", () => {
  test("should render conflicts page", async ({ page }) => {
    await page.goto("/synapse/conflicts");
    await expect(page.locator("h1")).toContainText("Conflicts");
  });

  test("should have status filter buttons", async ({ page }) => {
    await page.goto("/synapse/conflicts");
    await expect(page.getByRole("button", { name: /open/i })).toBeVisible();
    await expect(page.getByRole("button", { name: /resolved/i })).toBeVisible();
  });
});

test.describe("Synapse Connectors", () => {
  test("should render connectors page", async ({ page }) => {
    await page.goto("/synapse/connectors");
    await expect(page.locator("h1")).toContainText("Connectors");
  });

  test("should have add connector link", async ({ page }) => {
    await page.goto("/synapse/connectors");
    await expect(page.getByRole("link", { name: /add connector/i })).toBeVisible();
  });
});

test.describe("Synapse Search", () => {
  test("should render search page", async ({ page }) => {
    await page.goto("/synapse/search");
    await expect(page.locator("h1")).toContainText("Knowledge Search");
  });

  test("should have search input", async ({ page }) => {
    await page.goto("/synapse/search");
    await expect(page.getByPlaceholder(/ask anything/i)).toBeVisible();
  });
});

test.describe("Synapse Analytics", () => {
  test("should render analytics page", async ({ page }) => {
    await page.goto("/synapse/analytics");
    await expect(page.locator("h1")).toContainText("Analytics");
  });
});

test.describe("Synapse Onboarding", () => {
  test("should render onboarding page", async ({ page }) => {
    await page.goto("/synapse/onboarding");
    await expect(page.locator("h1")).toContainText("Onboarding");
  });
});

test.describe("Synapse Sidebar Navigation", () => {
  test("should have synapse section in sidebar", async ({ page }) => {
    await page.goto("/dashboard");
    await expect(page.getByText("Synapse")).toBeVisible();
    await expect(page.getByRole("link", { name: /knowledge graph/i })).toBeVisible();
    await expect(page.getByRole("link", { name: /decisions/i })).toBeVisible();
    await expect(page.getByRole("link", { name: /conflicts/i })).toBeVisible();
    await expect(page.getByRole("link", { name: /connectors/i })).toBeVisible();
    await expect(page.getByRole("link", { name: /search/i })).toBeVisible();
    await expect(page.getByRole("link", { name: /analytics/i })).toBeVisible();
    await expect(page.getByRole("link", { name: /onboarding/i })).toBeVisible();
  });
});
