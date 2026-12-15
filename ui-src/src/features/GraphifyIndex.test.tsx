import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fixtureFetch } from "../test/fixtures";
import { V2_ROUTES } from "../test/fixtures-v2";
import { GraphIndexOverview } from "./GraphIndexOverview";
import { GraphSearchBar } from "./GraphSearchBar";
import type { GraphOverview } from "./graphTypes";

vi.mock("react-force-graph-2d", () => ({
  default: () => <div data-testid="mock-fg-2d" />,
}));

import KnowledgeGraph from "./KnowledgeGraph";

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

function unlabelled(root: HTMLElement): string[] {
  const bad: string[] = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let node: Node | null;
  while ((node = walker.nextNode())) {
    const text = node.textContent ?? "";
    if (!/(^|[^A-Za-z0-9])\d/.test(text)) continue;
    const el = node.parentElement;
    if (!el) continue;
    if (el.closest("[data-provenance], code, pre, time, .font-mono, svg, h1, h2, h3, [data-figure-exempt]")) continue;
    bad.push(text.trim().slice(0, 60));
  }
  return bad;
}

function mountWithRouter(ui: React.ReactNode, initialPath = "/index") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/index" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("fetch", vi.fn(fixtureFetch));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Graphify Index components", () => {
  it("GraphIndexOverview renders 5 pipeline stages, breakdowns, and satisfies DV-005 provenance", async () => {
    const data = V2_ROUTES["/api/graph"] as GraphOverview;
    const onRebuild = vi.fn();
    const onInspect = vi.fn();
    const { container, getByRole, findByText } = render(
      <GraphIndexOverview data={data} rebuilding={false} onRebuild={onRebuild} onInspectFile={onInspect} />,
    );

    await findByText("How Graphify indexes this project");
    expect(container.textContent).toContain("Walk & Scope");
    expect(container.textContent).toContain("Structural index only");
    expect(unlabelled(container)).toEqual([]);

    fireEvent.click(getByRole("button", { name: /Rebuild graph/i }));
    expect(onRebuild).toHaveBeenCalledTimes(1);

    fireEvent.click(getByRole("button", { name: /Endpoints/i }));
    await findByText("GET /api/graph");
    expect(unlabelled(container)).toEqual([]);

    fireEvent.click(getByRole("button", { name: "bin/aspec_platform/serve.py" }));
    expect(onInspect).toHaveBeenCalledWith("bin/aspec_platform/serve.py");
  });

  it("GraphSearchBar filters instantly, navigates via keyboard, and supports Explain mode", async () => {
    const onSelect = vi.fn();
    const onContext = vi.fn();
    const data = V2_ROUTES["/api/graph"] as GraphOverview;
    const { container, getByRole } = mountWithRouter(
      <GraphSearchBar nodes={data.nodes} onSelectHit={onSelect} onContextResult={onContext} />,
    );

    const input = getByRole("combobox");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "backlog" } });

    await waitFor(() => expect(container.textContent).toContain("load_backlog"));
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSelect).toHaveBeenCalled();

    // Switch to Explain mode
    fireEvent.click(getByRole("button", { name: "Find" }));
    expect(getByRole("button", { name: "Explain" })).toBeTruthy();
  });

  it("KnowledgeGraph defaults to Map (2D), shows Inspector Token Proof, Explain pack_text, and What & How overview", async () => {
    const { container, findByText, getByRole } = mountWithRouter(
      <KnowledgeGraph />,
      "/index?file=bin%2Fagent-spec-backlog.py",
    );

    await findByText("99.1");
    expect(container.textContent).toContain("99.1% saved");
    expect(container.textContent).toContain("Direct callers");
    expect(getByRole("button", { name: /Map \(2D\)/i })).toBeTruthy();
    expect(unlabelled(container)).toEqual([]);

    // Switch to Symbols tab and expand a symbol caller/callee card
    fireEvent.click(getByRole("button", { name: /Symbols/i }));
    await findByText("load_backlog");
    expect(unlabelled(container)).toEqual([]);

    // Switch to What & How It's Indexed view
    fireEvent.click(getByRole("tab", { name: /What & How It's Indexed/i }));
    await findByText("How Graphify indexes this project");
    expect(container.textContent).toContain("Operator CLI commands");
    expect(unlabelled(container)).toEqual([]);
  });

  it("KnowledgeGraph Explain mode renders pack_text and deterministic edges without unlabelled figures", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/graph/search") && url.includes("mode=context")) {
        return Promise.resolve(new Response(JSON.stringify({
          query: "sync process",
          mode: "context",
          hits: [],
          context_files: [{ kind: "file", id: "bin/agent-spec-backlog.py", file: "bin/agent-spec-backlog.py", reason: "match", score: 10 }],
          edges: [{ source: "bin/agent-spec-digest.py", target: "bin/agent-spec-backlog.py", type: "imports", confidence: "extracted" }],
          pack_text: "=== context for: sync process ===\n  bin/agent-spec-backlog.py",
          cli_command: 'python3 ./.agent-spec/bin/graphify-cli.py context "sync process"',
          console_prompt: "Using graphify context",
          token_proof: { raw_bytes: 7066, graphify_bytes: 120, raw_tokens_est: 1766, graphify_tokens_est: 30, reduction_pct: 98.3, files_compared: 1 },
        }), { status: 200 }));
      }
      return fixtureFetch(input);
    }));
    const { container, findByText } = mountWithRouter(
      <KnowledgeGraph />,
      "/index?explain=sync%20process",
    );
    await findByText(/Explain: sync process/);
    expect(container.textContent).toContain("=== context for: sync process ===");
    expect(container.textContent).toContain("extracted");
    expect(unlabelled(container)).toEqual([]);
  });

  it("KnowledgeGraph renders empty recovery CTA when graph is not built", async () => {
    const posts: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input).split("?")[0];
      if (init?.method === "POST") {
        posts.push(JSON.parse(String(init.body)));
        return Promise.resolve(new Response(JSON.stringify({ ok: true }), { status: 200 }));
      }
      if (path === "/api/graph") {
        return Promise.resolve(new Response(JSON.stringify({ built: false, state: "missing", nodes: [], edges: [], stats: {} }), { status: 200 }));
      }
      return fixtureFetch(input);
    }));

    const { findByText, getByRole } = mountWithRouter(<KnowledgeGraph />);
    await findByText("Graphify index is not built yet");
    fireEvent.click(getByRole("button", { name: /Build Graphify Index/i }));
    await waitFor(() => expect(posts).toEqual([{ action: "rebuild-graph" }]));
  });
});
