import { describe, expect, it } from "vitest";
import { galaxyScene, type Galaxy } from "./ContextGalaxy";
import { constellationScene, type MeshGraph } from "./RepoConstellation";
import { flyTargets, register3D } from "../lib/fly3d";

describe("context galaxy (H-080)", () => {
  const g: Galaxy = {
    session_id: "c1", provenance: "measured", totals: { files: 2, entered: 900, kept_out: 400, truncated: false },
    nodes: [
      { id: "chat", kind: "chat", label: "this chat" },
      { id: "req:g1", kind: "request", label: "request #1", trace_id: "g1" },
      { id: "file:src/a.py", kind: "file", label: "src/a.py", how: "ranged", tokens: 100, kept_out: 400, trace_id: "g1", span_id: "s1", provenance: "measured" },
      { id: "kept:src/a.py", kind: "kept", label: "src/a.py (kept out)", how: "ranged", tokens: 400, trace_id: "g1", span_id: "s1" },
      { id: "file:big.py", kind: "file", label: "big.py", how: "whole", tokens: 800, trace_id: "g1", span_id: "s2", provenance: "estimated" },
    ],
    links: [{ source: "chat", target: "req:g1" }, { source: "req:g1", target: "file:src/a.py" }, { source: "file:src/a.py", target: "kept:src/a.py" }],
  };
  it("sizes files by tokens, fades what was kept out and says how each entered", () => {
    const s = galaxyScene(g);
    const by = new Map(s.nodes.map((n) => [n.id, n]));
    expect(by.get("file:big.py")!.val).toBeGreaterThan(by.get("file:src/a.py")!.val);
    expect(by.get("kept:src/a.py")!.color).toMatch(/^rgba\(.*0\.22\)$/);
    expect(by.get("file:big.py")!.label).toContain("via whole file (estimated)");
    expect(s.links).toHaveLength(3);
  });
});

describe("repo constellation (H-081)", () => {
  const g: MeshGraph = {
    built: true, truncated: false, repos: ["api", "lib"],
    nodes: [{ id: "api:routes.py", repo: "api", path: "routes.py" }, { id: "lib:money.py", repo: "lib", path: "money.py" }, { id: "api:bus.py", repo: "api", path: "bus.py" }],
    edges: [{ source: "api:routes.py", target: "lib:money.py", type: "imports", cross_repo: true }, { source: "api:routes.py", target: "api:bus.py", type: "imports", cross_repo: false }],
  };
  it("clusters files on repo hubs, arcs cross-repo edges and plays particles in the blast radius", () => {
    const quiet = constellationScene(g, new Set());
    expect(quiet.nodes.filter((n) => n.id.startsWith("repo:"))).toHaveLength(2);
    const cross = quiet.links.find((l) => l.source === "api:routes.py" && l.target === "lib:money.py")!;
    expect(cross.curvature).toBeGreaterThan(0);
    expect(cross.particles).toBe(0);
    const hot = constellationScene(g, new Set(["lib:money.py", "api:routes.py"]));
    expect(hot.links.find((l) => l.target === "lib:money.py" && l.source === "api:routes.py")!.particles).toBe(3);
    expect(hot.links.find((l) => l.target === "api:bus.py")!.particles).toBe(0);
  });
});

describe("fly-to registry (H-082)", () => {
  it("lists mounted views' nodes for the palette and forgets a view on unmount", () => {
    const flown: string[] = [];
    const off = register3D("Galaxy", () => [{ id: "f1", label: "src/auth.py" }, { id: "f2", label: "src/db.py" }], (id) => { flown.push(id); return true; });
    const hits = flyTargets("auth");
    expect(hits.map((h) => [h.view, h.target.id])).toEqual([["Galaxy", "f1"]]);
    hits[0].fly();
    expect(flown).toEqual(["f1"]);
    off();
    expect(flyTargets("auth")).toEqual([]);
  });
});

describe("composer background (H-082)", () => {
  it("hands the composer the linear value, which sRGB output encodes back to the palette colour", async () => {
    const { toLinearHex } = await import("./Scene3D");
    expect(toLinearHex("#0b101b")).toBe("#010103");
    expect(toLinearHex("#ffffff")).toBe("#ffffff");
    expect(toLinearHex("hsl(0 0% 0%)")).toBe("hsl(0 0% 0%)");
  });
});

describe("compact numbers (H-061 browser check)", () => {
  it("formats negatives like positives", async () => {
    const { compact } = await import("./SkillSavings");
    expect([compact(1_300_000), compact(84_900), compact(-14_266), compact(-950)]).toEqual(["1.3M", "84.9k", "-14.3k", "-950"]);
  });
});
