import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Shell } from "./Shell";

function renderShell() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route element={<Shell />}>
            <Route path="/" element={<div>Content area</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Shell sidebar", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(JSON.stringify({}), { status: 200, headers: { "content-type": "application/json" } })),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("collapses and expands the left navigation rail and persists preference", () => {
    renderShell();
    const aside = screen.getByLabelText("Primary navigation");
    const collapseBtn = screen.getByRole("button", { name: "Collapse sidebar" });

    expect(aside.className).toContain("lg:w-48");
    expect(collapseBtn.getAttribute("aria-expanded")).toBe("true");

    fireEvent.click(collapseBtn);

    const expandBtn = screen.getByRole("button", { name: "Expand sidebar" });
    expect(aside.className).toContain("w-[56px]");
    expect(aside.className).not.toContain("lg:w-48");
    expect(expandBtn.getAttribute("aria-expanded")).toBe("false");
    expect(localStorage.getItem("aspec-sidebar-collapsed")).toBe("1");

    fireEvent.keyDown(window, { key: "b", ctrlKey: true });
    expect(screen.getByRole("button", { name: "Collapse sidebar" }).getAttribute("aria-expanded")).toBe("true");
    expect(localStorage.getItem("aspec-sidebar-collapsed")).toBe("0");
  });
});
