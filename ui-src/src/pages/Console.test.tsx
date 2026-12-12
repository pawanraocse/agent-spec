import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Console } from "./Console";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Agent Console", () => {
  it("shows install and setup steps when no backend is available", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          new Response(
            JSON.stringify({
              enabled: false,
              backend: null,
              models: [],
              default_model: null,
              endpoint: null,
              hint: "No agent backend found",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        ),
      ),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { findByText } = render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Console />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await findByText(/No agent backend detected/);
    await findByText(/curl https:\/\/cursor\.com\/install -fsS \| bash/);
    await findByText(/cursor-agent login/);
    await findByText(/ollama pull qwen2\.5-coder:7b/);
  });

  it("shows and sends selected model for cursor-agent", async () => {
    const posts: Record<string, unknown>[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (init?.method === "POST") {
          posts.push(JSON.parse(String(init.body)));
          return Promise.resolve(
            new Response(JSON.stringify({ ok: false, error: "stopped_for_test" }), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url === "/api/agent/status") {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                enabled: true,
                backend: "cursor-agent",
                models: ["auto", "claude-sonnet-5-5-high"],
                default_model: "auto",
                model_labels: { auto: "Auto (default)", "claude-sonnet-5-5-high": "Claude Sonnet 5.5 High" },
                endpoint: null,
                hint: null,
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        return Promise.resolve(new Response("{}", { status: 200 }));
      }),
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { findByLabelText, getByLabelText, getByRole } = render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Console />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const sel = (await findByLabelText("Model")) as HTMLSelectElement;
    expect(sel.value).toBe("auto");
    fireEvent.change(sel, { target: { value: "claude-sonnet-5-5-high" } });
    fireEvent.change(getByLabelText("Prompt"), { target: { value: "hello" } });
    fireEvent.click(getByRole("button", { name: "Send" }));

    await waitFor(() => expect(posts).toEqual([{ prompt: "hello", mode: "ask", model: "claude-sonnet-5-5-high" }]));
  });
});
