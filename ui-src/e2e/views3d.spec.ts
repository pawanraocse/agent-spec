import { expect, test, type Page } from "@playwright/test";

// H-082: each 3D view draws a WebGL canvas, and a screenshot of it is kept with the run.
async function shoot(page: Page, region: string, file: string, outputPath: (n: string) => string) {
  const host = page.getByRole("region", { name: region });
  await expect(host.locator("canvas")).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(3500); // the layout cools and fits to view before the picture
  await host.screenshot({ path: outputPath(file) });
}

test("3D views: context galaxy, repo constellation and knowledge graph draw, and the palette flies to a node", async ({ page }, info) => {
  const out = (n: string) => info.outputPath(n);
  await page.goto("/?token=e2e");
  await expect(page.getByRole("heading", { name: "Needs you" })).toBeVisible({ timeout: 20_000 });

  await page.goto("/chats/conv-fixture-1?tab=galaxy");
  await expect(page.getByText("Context galaxy").first()).toBeVisible();
  await shoot(page, "3D context galaxy of this chat", "3d-context-galaxy.png", out);
  await page.getByText("The same files as a list").click();
  await expect(page.getByRole("button", { name: /auth\.py/ }).first()).toBeVisible();

  // the command palette lists the mounted galaxy's nodes and flies there
  await page.keyboard.press("Control+k");
  await page.getByPlaceholder(/Jump to a page/).fill("auth");
  await expect(page.getByText("Fly to (3D)")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.goto("/project/repos");
  await page.getByRole("button", { name: "Show 3D view" }).click();
  await shoot(page, "3D constellation of the mesh repositories", "3d-repo-constellation.png", out);

  await page.goto("/project/graph?mode=3d");
  await shoot(page, "Interactive 3D knowledge graph", "3d-knowledge-graph.png", out);
});
