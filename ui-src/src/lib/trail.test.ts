import { describe, expect, it } from "vitest";
import { crumbHref, readTrail, withTrail } from "./trail";

describe("drill trail (H-076)", () => {
  it("carries every hop in the URL and links each crumb back with the hops before it", () => {
    const chat = withTrail("/chats/c1?tab=savings", { label: "Savings ledger", to: "/impact" }, []);
    const trail1 = readTrail(chat.split("?")[1]);
    expect(trail1).toEqual([{ label: "Savings ledger", to: "/impact" }]);
    const req = withTrail("/requests/g1", { label: "Chat savings", to: chat }, trail1);
    const trail2 = readTrail(req.split("?")[1]);
    expect(trail2.map((c) => c.label)).toEqual(["Savings ledger", "Chat savings"]);
    expect(trail2[1].to).toBe("/chats/c1?tab=savings"); // its own `from` is dropped, rebuilt on the way back
    expect(crumbHref(trail2, 0)).toBe("/impact");
    expect(readTrail(crumbHref(trail2, 1).split("?")[1])).toEqual(trail1);
  });

  it("ignores a hand-edited or foreign trail", () => {
    expect(readTrail("from=not-json")).toEqual([]);
    expect(readTrail(`from=${encodeURIComponent(JSON.stringify([{ label: "x", to: "https://evil.example" }]))}`)).toEqual([]);
  });
});
