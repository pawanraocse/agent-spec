import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RunDetail } from "./Runs";
import { V2_ROUTES } from "../test/fixtures-v2";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function mount() {
  vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
    const path = new URL(String(input), "http://x").pathname;
    const body = (V2_ROUTES as Record<string, unknown>)[path] ?? {};
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } }));
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/runs/req-1"]}>
        <Routes><Route path="/runs/:id" element={<RunDetail />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("run page cost and critical path (H-072)", () => {
  it("shows tokens, cost and model per step and marks the critical path", async () => {
    const { getByTestId, getByRole, getByText } = mount();
    await waitFor(() => expect(getByTestId("critical-path")).toBeTruthy());
    expect(getByTestId("critical-path").textContent).toContain("Read → agent-spec-search");
    expect(getByTestId("critical-path").textContent).toContain("2700");
    expect(getByRole("button", { name: "agent-spec-search, on the critical path" })).toBeTruthy();
    expect(getByText("$0.0042")).toBeTruthy();
    expect(getByText(/· fast/)).toBeTruthy();
  });

  it("shows a step's derived write set and what it waited behind (H-071)", async () => {
    const { getByTestId, getByRole } = mount();
    await waitFor(() => expect(getByTestId("critical-path")).toBeTruthy());
    fireEvent.click(getByRole("button", { name: "agent-spec-search, on the critical path" }));
    // The step detail renders after the click resolves; wait for it instead of racing it.
    await waitFor(() => expect(getByTestId("step-writes").textContent).toContain("blast radius of src/y.py"));
    expect(getByTestId("step-waited").textContent).toMatch(/Read\s*shares src\/y\.py/);
  });
});
