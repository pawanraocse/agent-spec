import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fixtureFetch } from "../test/fixtures";
import { Project } from "./Project";

function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="loc-path">{loc.pathname}</div>;
}

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(fixtureFetch));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Project space tabs", () => {
  it("keeps absolute /project/* URLs when switching tabs repeatedly", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { getByRole, getByTestId } = render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/project/skills"]}>
          <Routes>
            <Route path="project/*" element={<><Project /><LocationProbe /></>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const skillsTab = getByRole("link", { name: "Skills & workflows" });
    const reposTab = getByRole("link", { name: "Repos" });
    const healthTab = getByRole("link", { name: "Health" });

    expect(skillsTab.getAttribute("href")).toBe("/project/skills");
    fireEvent.click(skillsTab);
    expect(getByTestId("loc-path").textContent).toBe("/project/skills");

    fireEvent.click(reposTab);
    expect(getByTestId("loc-path").textContent).toBe("/project/repos");

    fireEvent.click(skillsTab);
    expect(getByTestId("loc-path").textContent).toBe("/project/skills");

    fireEvent.click(healthTab);
    expect(getByTestId("loc-path").textContent).toBe("/project/health");
  });
});
