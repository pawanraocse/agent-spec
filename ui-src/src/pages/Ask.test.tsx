import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ROUTES } from "../test/fixtures";
import { Ask, AnswerCard, unverifiedReasons, type Answer } from "./Ask";

const base: Answer = { text: "Traces are built in `buildFromEvents` [1].", model: "ollama:fake", cited: [1], uncited: false, invalid_cites: [], phantoms: [] };

afterEach(cleanup);

describe("AnswerCard (H-064)", () => {
  it("shows a verified answer open, with the grounding strip", () => {
    const { getByText, queryByText } = render(<AnswerCard answer={base} sources={3} />);
    expect(unverifiedReasons(base)).toEqual([]);
    expect(getByText(/Traces are built in/)).toBeTruthy();
    expect(queryByText("Unverified: show anyway")).toBeNull();
    expect(getByText("Every citation and name resolves")).toBeTruthy();
  });

  it.each([
    ["no valid citation", { cited: [], uncited: true }, "cites no source"],
    ["an invented citation", { invalid_cites: [9] }, "1 invented citation"],
    ["a phantom name", { phantoms: ["buildFromHooks"] }, "1 name not in the repo"],
  ])("collapses an answer with %s until asked", (_label, patch, reason) => {
    const a = { ...base, ...patch } as Answer;
    expect(unverifiedReasons(a)).toContain(reason);
    const { getByText, queryByText, getByRole } = render(<AnswerCard answer={a} sources={3} />);
    expect(queryByText(/Traces are built in/)).toBeNull();
    expect(getByText(new RegExp(`Unverified: .*${reason}`))).toBeTruthy();
    fireEvent.click(getByRole("button", { name: "Unverified: show anyway" }));
    expect(getByText(/Traces are built in/)).toBeTruthy();
    expect(getByRole("button", { name: "Hide answer" }).getAttribute("aria-expanded")).toBe("true");
  });

  it("lists the phantom names in the grounding strip", () => {
    const { getByText } = render(<AnswerCard answer={{ ...base, phantoms: ["buildFromHooks", "src/nope.py"] }} sources={3} />);
    expect(getByText("buildFromHooks")).toBeTruthy();
    expect(getByText("src/nope.py")).toBeTruthy();
    expect(getByText(/2 names not in the repo\./)).toBeTruthy();
  });
});

describe("RepoFreshness (H-078)", () => {
  it("lists only stale repos with the reason, the drift and a Rebuild button", async () => {
    const { QueryClient, QueryClientProvider } = await import("@tanstack/react-query");
    const { RepoFreshness } = await import("./Ask");
    const repos = [
      { repo_id: "hub", path: "/h", hub: true, indexed: true, freshness: { indexed: true, age_s: 600, stale: false } },
      { repo_id: "api", path: "/a", hub: false, indexed: true, freshness: { indexed: true, age_s: 2 * 86400, stale: true, drift: true, head: "abc1234", current_head: "def5678", reason: "HEAD moved since the index was built; index older than a day" } },
    ];
    const { getByText, queryByText, getByRole } = render(<QueryClientProvider client={new QueryClient()}><RepoFreshness repos={repos} /></QueryClientProvider>);
    expect(getByText("api")).toBeTruthy();
    expect(queryByText("hub")).toBeNull();
    expect(getByText(/HEAD moved since the index was built/)).toBeTruthy();
    expect(getByText("def5678")).toBeTruthy();
    expect(getByRole("button", { name: "Rebuild" })).toBeTruthy();
  });
});

describe("Ask repository scope (H-062)", () => {
  it("reads the scope from the URL and sends it with the question", async () => {
    const calls: string[] = [];
    const repos = [{ repo_id: "hub", hub: true, path: "/h", indexed: true }, { repo_id: "api", hub: false, path: "/a", indexed: true }];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      calls.push(String(url));
      const body = String(url).includes("/api/search/repos") ? { repos }
        : String(url).includes("/api/ask") ? ROUTES["/api/ask"]
        : String(url).includes("/api/index") ? ROUTES["/api/index"]
        : {};
      return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
    }));
    const { findByRole } = render(
      <QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={["/ask?q=money&repos=all"]}><Ask /></MemoryRouter></QueryClientProvider>);
    const select = (await findByRole("combobox", { name: "Repositories" })) as HTMLSelectElement;
    expect(select.value).toBe("all");
    await waitFor(() => expect(calls.some((c) => c.includes("/api/ask?") && c.includes("repos=all"))).toBe(true));
    vi.unstubAllGlobals();
  });
});
