import { expect, test } from "@playwright/test";

// DV-061: Live -> request -> inspector -> Coach -> Learning against fixture data.
test("live request, inspector, coach and learning", async ({ page }) => {
  await page.goto("/?token=e2e"); // the token is accepted on the index only; it sets the cookie
  await expect(page.getByRole("heading", { name: "Needs you" })).toBeVisible({ timeout: 20_000 }); // Today, the landing page
  await page.goto("/requests");
  await expect(page.getByText("why does the login test fail").first()).toBeVisible();
  await expect(page.getByRole("tab", { name: /Orchestration/ })).toBeVisible();
  await page.getByRole("tab", { name: /Orchestration/ }).click(); // the request opens on Impact
  await expect(page.locator(".react-flow__node").first()).toBeVisible();

  // inspector from the waterfall: the subagent span shows its task and summary
  await page.locator("button", { hasText: "agent-spec-search" }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("Find every caller of login()")).toBeVisible();
  await expect(dialog.getByText(/3 callers/)).toBeVisible();
  await page.keyboard.press("Escape");

  await page.getByRole("tab", { name: /Responses/ }).click();
  await expect(page.getByText(/session` is undefined when the token expires/)).toBeVisible();

  await page.getByRole("tab", { name: /Review/ }).click();
  await expect(page.getByText("Shell test run timed out")).toBeVisible();

  await page.getByRole("link", { name: "Impact" }).click();
  await page.getByRole("link", { name: "Coach" }).click();
  await expect(page.getByText("Top issues")).toBeVisible();
  await expect(page.getByText("Shell test run timed out").first()).toBeVisible();

  await page.getByRole("link", { name: "Learning" }).click();
  await expect(page.getByText("narrow test runs").first()).toBeVisible();
});

// PI-005/PI-006: the background index answers a question about a past request, and the
// request's Outcome tab shows measured signals.
test("ask the project, then open the request's outcome", async ({ page }) => {
  await page.goto("/?token=e2e");
  await page.getByRole("link", { name: "Ask" }).click();
  await page.getByLabel("Ask about this project").fill("login test fail");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Sources" })).toBeVisible();
  await expect.poll(async () => page.getByText("Nothing matched").count(), { timeout: 10_000 }).toBe(0);
  const hit = page.getByRole("link", { name: /why does the login test fail/ }).first();
  await expect(hit).toBeVisible();
  await expect(page.getByRole("button", { name: "Copy prompt for Cursor" })).toBeVisible();
  await hit.click();
  await page.getByRole("tab", { name: /Outcome/ }).click();
  await expect(page.getByText("Measured signals")).toBeVisible();
  await expect(page.getByText("Verified after last edit")).toBeVisible();
});

test("graphify index explorer: instant search, token proof, and what/how pipeline", async ({ page }) => {
  await page.goto("/?token=e2e");
  await page.goto("/project/graph");
  await expect(page.getByRole("tab", { name: "Explorer" })).toBeVisible();

  const search = page.getByLabel("Search graph files, symbols, endpoints, topics or task context");
  await search.fill("verify_token");
  await expect(page.getByRole("option", { name: /verify_token/ }).first()).toBeVisible();
  await page.getByRole("option", { name: /verify_token/ }).first().click();

  await expect(page.getByText(/Token proof/i)).toBeVisible();
  await expect(page.getByText(/% saved/i)).toBeVisible();

  await page.getByRole("tab", { name: /What & How It's Indexed/i }).click();
  await expect(page.getByText("How Graphify indexes this project")).toBeVisible();
  await expect(page.getByText("Walk & Scope")).toBeVisible();
});

test("context explorer: donut, per-turn breakdown, interactive tree, and turn inspector", async ({ page }) => {
  await page.goto("/?token=e2e");
  await page.goto("/chats/conv-fixture-1");
  await expect(page.getByRole("heading", { name: "Context Composition" })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole("heading", { name: "Per-Turn Context Footprint" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Context Tree" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Turn inspector/ })).toBeVisible();
  await expect(page.getByText("Turn 1").first()).toBeVisible();

  await page.getByRole("button", { name: /Collapse All/i }).click();
  await page.getByRole("button", { name: /Expand All/i }).click();

  await page.getByRole("button", { name: "Explain with AI" }).click();
  await expect(page.getByText(/Ollama unavailable|Local AI explanation/i)).toBeVisible({ timeout: 10_000 });

  await page.getByRole("button", { name: "Savings" }).click();
  await page.getByRole("button", { name: "Context Explorer" }).click();
  await expect(page.getByText(/why does the login test fail/).first()).toBeVisible();
});

// H-076: ledger row -> chat savings tab -> request -> span, and the breadcrumb walks back.
test("savings ledger drills to a span and the breadcrumbs lead back", async ({ page }) => {
  await page.goto("/?token=e2e");
  await page.goto("/impact");
  const ledger = page.getByRole("button", { name: /^Ranged reads instead of whole files/ });
  await expect(ledger).toBeVisible({ timeout: 20_000 });
  await ledger.click();
  await page.locator('a[href*="/chats/conv-fixture-1?tab=savings"]').first().click();
  await expect(page).toHaveURL(/\/chats\/conv-fixture-1\?.*tab=savings/);
  const crumbs = page.getByRole("navigation", { name: "Breadcrumb" });
  await expect(crumbs.getByRole("link", { name: "Savings ledger" })).toBeVisible();

  await page.getByRole("link", { name: /request #1/ }).click();
  await expect(page).toHaveURL(/\/requests\/gen-fixture-1/);
  await expect(crumbs.getByRole("link", { name: "Chat savings" })).toBeVisible();
  await page.getByRole("tab", { name: /Orchestration/ }).click();
  await page.locator("button", { hasText: "agent-spec-search" }).first().click();
  await expect(page).toHaveURL(/span=/);
  await page.keyboard.press("Escape");

  await crumbs.getByRole("link", { name: "Chat savings" }).click();
  await expect(page).toHaveURL(/\/chats\/conv-fixture-1\?.*tab=savings/);
  await page.getByRole("navigation", { name: "Breadcrumb" }).getByRole("link", { name: "Savings ledger" }).click();
  await expect(page).toHaveURL(/\/impact$/);
});
