import { cleanup, render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { PhantomCard, type PhantomReport } from "./Coach";

afterEach(cleanup);

const report: PhantomReport = {
  days: 14, replies_checked: 9, provenance: "measured",
  chats: [{ session_id: "conv-1", name: "fix login", phantoms: 3, names: [{ name: "session_cache.py", count: 2 }, { name: "LoginGuard", count: 1 }], requests: ["gen-1", "gen-2"] }],
};

describe("PhantomCard (H-065)", () => {
  it("lists phantom names per chat with links to the requests", () => {
    const { getByText, getAllByRole } = render(<MemoryRouter><PhantomCard data={report} /></MemoryRouter>);
    expect(getByText("fix login").getAttribute("href")).toBe("/chats/conv-1");
    expect(getByText("LoginGuard")).toBeTruthy();
    const links = getAllByRole("link").map((l) => l.getAttribute("href"));
    expect(links).toContain("/requests/gen-1");
    expect(links).toContain("/requests/gen-2");
  });

  it("says when every checked name resolved", () => {
    const { getByText } = render(<MemoryRouter><PhantomCard data={{ ...report, chats: [] }} /></MemoryRouter>);
    expect(getByText("Every checked name resolves")).toBeTruthy();
  });
});
