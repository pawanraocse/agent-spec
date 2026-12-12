import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { SessionContextData } from "../api/traces";
import { ContextExplorer } from "./ContextExplorer";
import { V2_ROUTES } from "../test/fixtures-v2";

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

beforeAll(() => {
  (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = RO;
});

afterEach(() => {
  cleanup();
});

describe("ContextExplorer", () => {
  const sample = V2_ROUTES["/api/sessions/conv-1/context"] as SessionContextData;

  it("renders header stats, 8 categories, search/bloat filters, and Expand/Collapse All", () => {
    const { getAllByText, getByText, getByPlaceholderText, getByRole, queryByText } = render(
      <MemoryRouter>
        <ContextExplorer data={sample} />
      </MemoryRouter>,
    );

    expect(getAllByText("why does login fail").length).toBeGreaterThanOrEqual(1);
    expect(getByText("Context window")).toBeTruthy();
    expect(getByText("Fixed base")).toBeTruthy();
    expect(getByText("Estimated (chars ÷ 4)")).toBeTruthy();
    expect(getByText("agent-spec.mdc")).toBeTruthy();

    // Search filters tree down cleanly
    const search = getByPlaceholderText(/Filter categories/);
    fireEvent.change(search, { target: { value: "Read Tool" } });
    expect(getAllByText("Read Tool").length).toBeGreaterThanOrEqual(1);
    expect(queryByText("Configured subagent definitions")).toBeNull();

    fireEvent.change(search, { target: { value: "" } });
    fireEvent.click(getByRole("button", { name: /Collapse All/i }));
    expect(queryByText("Result: 84KB output")).toBeNull();

    fireEvent.click(getByRole("button", { name: /Expand All/i }));
    expect(getByText("Result: 84KB output")).toBeTruthy();
  });

  it("calls POST explain-turn and displays Ollama AI explanation", async () => {
    const fetchSpy = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          ok: true,
          mode: "ollama",
          model: "ollama:qwen2.5:7b",
          turn: 1,
          diagnosis: sample.categories[7].children[0].diagnosis,
          explanation: "- Summary: Login file read whole.\n- Fix: Use ranged reads.",
          fallback_prompt: "Analyze Turn 1",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    (globalThis as unknown as { fetch: unknown }).fetch = fetchSpy;

    const { getByRole, findByText } = render(
      <MemoryRouter>
        <ContextExplorer data={sample} />
      </MemoryRouter>,
    );

    fireEvent.click(getByRole("button", { name: /Explain with AI/i }));
    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1));
    expect(fetchSpy.mock.calls[0][0]).toBe("/api/sessions/conv-1/explain-turn");
    expect(await findByText(/Local AI explanation/)).toBeTruthy();
    expect(await findByText(/Use ranged reads/)).toBeTruthy();
  });

  it("surfaces backend error cleanly when explain-turn returns non-ok JSON", async () => {
    const fetchSpy = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ error: "turn 1 not found" }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      }),
    );
    (globalThis as unknown as { fetch: unknown }).fetch = fetchSpy;

    const { getByRole, findByText, queryByText } = render(
      <MemoryRouter>
        <ContextExplorer data={sample} />
      </MemoryRouter>,
    );

    fireEvent.click(getByRole("button", { name: /Explain with AI/i }));
    expect(await findByText("turn 1 not found")).toBeTruthy();
    expect(queryByText(/Ollama Unavailable/)).toBeNull();
  });

  it("focuses initialTurn and shows turn breakdown items with Ask in Console link", () => {
    const { getByText, getByRole } = render(
      <MemoryRouter>
        <ContextExplorer data={sample} initialTurn={1} />
      </MemoryRouter>,
    );
    expect(getByText(/Turn breakdown/)).toBeTruthy();
    const askLink = getByRole("link", { name: /Ask in Console/i });
    expect(askLink.getAttribute("href")).toContain("/console?prompt=");
  });
});
