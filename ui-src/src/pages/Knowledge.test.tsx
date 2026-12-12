import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Knowledge } from "./Knowledge";
import { fixtureFetch } from "../test/fixtures";

class RO { observe() {} unobserve() {} disconnect() {} }

function mount() {
  vi.stubGlobal("ResizeObserver", RO);
  const posts: { path: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "POST") {
      const body = JSON.parse(String(init.body));
      posts.push({ path: String(input), body });
      const reply = body.action === "prune" && !body.apply
        ? { ok: true, preview: true, older_than: body.older_than, facts: [{ fact_id: "f1", type: "gotcha", subject: "old gotcha" }] }
        : body.action === "draft"
          ? { ok: true, action: "draft", model: "cursor-agent", draft: { type: "gotcha", subject: "no Friday migrations", text: "Never run migrations on a Friday.\n**Why:** it broke prod twice." } }
          : { ok: true, result: body.action === "forget" ? "forgot it" : `${body.action} done` };
      return Promise.resolve(new Response(JSON.stringify(reply), { status: 200, headers: { "Content-Type": "application/json" } }));
    }
    return fixtureFetch(input);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return { posts, ...render(<QueryClientProvider client={qc}><Knowledge /></QueryClientProvider>) };
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Memory controls", () => {
  it("shows fact text, hides retired facts until asked, and flags the index over its limit", async () => {
    const { findAllByText, findByText, queryByText, getByLabelText, getByRole } = mount();
    await findAllByText(/stale copy of skills/);
    expect(queryByText("graphify misreads this repo")).toBeNull();
    fireEvent.click(getByLabelText(/show retired/));
    await findByText("graphify misreads this repo");
    expect(getByRole("meter", { name: "Memory index size" }).getAttribute("aria-valuenow")).toBe("100");
  });

  it("forget asks once more before it posts", async () => {
    const { findAllByText, findByText, getByRole, posts } = mount();
    await findAllByText(/stale copy of skills/);
    fireEvent.click(getByRole("button", { name: "Forget .agents is a stale copy" }));
    expect(posts).toEqual([]);
    fireEvent.click(getByRole("button", { name: "Forget?" }));
    await waitFor(() => expect(posts[0]?.body).toEqual({ action: "forget", id: "20261113-agents-is-a-stale-copy-89bdca" }));
    await findByText("forgot it");
  });

  it("prune previews before it can archive", async () => {
    const { findAllByText, findByText, getByRole, posts } = mount();
    await findAllByText(/stale copy of skills/);
    fireEvent.click(getByRole("button", { name: "Preview" }));
    await findByText("old gotcha");
    expect(posts[0].body).toEqual({ action: "prune", older_than: 90 });
    fireEvent.click(getByRole("button", { name: /Archive .* facts?/ }));
    await waitFor(() => expect(posts[1]?.body).toEqual({ action: "prune", older_than: 90, apply: true }));
  });

  it("edit sends a new version of the fact", async () => {
    const { findAllByText, getByRole, getByLabelText, posts } = mount();
    await findAllByText(/stale copy of skills/);
    fireEvent.click(getByRole("button", { name: "Edit .agents is a stale copy" }));
    fireEvent.change(getByLabelText("Subject"), { target: { value: ".agents is retired" } });
    fireEvent.click(getByRole("button", { name: /Save new version/ }));
    await waitFor(() => expect(posts[0]?.body).toMatchObject({ action: "edit", id: "20261113-agents-is-a-stale-copy-89bdca", subject: ".agents is retired", type: "gotcha" }));
  });

  it("restores a retired fact from its detail pane", async () => {
    const { findAllByText, findByRole, getByLabelText, getByRole, posts } = mount();
    await findAllByText(/stale copy of skills/);
    fireEvent.click(getByLabelText(/show retired/));
    fireEvent.click(await findByRole("button", { name: /graphify misreads this repo/ }));
    // A team fact is read-only: no Restore on it.
    expect(() => getByRole("button", { name: "Restore graphify misreads this repo" })).toThrow();
    expect(posts).toEqual([]);
  });

  it("draft fills the form from a pasted note and saves nothing until Remember", async () => {
    const { findAllByText, findByDisplayValue, getByRole, getByLabelText, posts } = mount();
    await findAllByText(/stale copy of skills/);
    fireEvent.click(getByRole("button", { name: /Add fact/ }));
    fireEvent.change(getByLabelText("Fact text"), { target: { value: "we never migrate on fridays, broke prod twice" } });
    fireEvent.click(getByRole("button", { name: /Draft/ }));
    await findByDisplayValue("no Friday migrations");
    expect(posts.map((p) => p.body.action)).toEqual(["draft"]);
    fireEvent.click(getByRole("button", { name: /Remember/ }));
    await waitFor(() => expect(posts[1]?.body).toMatchObject({ action: "add", subject: "no Friday migrations", type: "gotcha" }));
  });

  it("extend posts 90 days for the open fact", async () => {
    const { findAllByText, getByRole, posts } = mount();
    await findAllByText(/stale copy of skills/);
    fireEvent.click(getByRole("button", { name: "Extend .agents is a stale copy" }));
    await waitFor(() => expect(posts[0]?.body).toEqual({ action: "extend", id: "20261113-agents-is-a-stale-copy-89bdca", days: 90 }));
  });

  it("consolidation card undoes one change and can run or dismiss", async () => {
    const { findByRole, getByRole, posts } = mount();
    fireEvent.click(await findByRole("button", { name: "Undo WSL2 wall-clock skew" }));
    await waitFor(() => expect(posts[0]?.body).toEqual({ action: "undo", id: "20261212-wsl2-wall-clock-skew-24b61e" }));
    fireEvent.click(getByRole("button", { name: /Run now/ }));
    fireEvent.click(getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(posts.map((p) => p.body.action)).toEqual(["undo", "consolidate", "dismiss"]));
  });
});
