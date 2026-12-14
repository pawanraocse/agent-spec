import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { selectViewportGraph, type GraphOverview, type ViewportFilter } from "./graphTypes";
import { EdgeLegend } from "./KnowledgeGraph";

const overview: GraphOverview = {
  nodes: [
    { id: "bin/a.py", layer: "unknown" },
    { id: "bin/b.py", layer: "unknown" },
    { id: "bin/c.py", layer: "unknown" },
  ],
  edges: [{ source: "bin/a.py", target: "bin/b.py", type: "imports" }],
  invoke_edges: [{ source: "bin/b.py", target: "bin/c.py", type: "invokes", detail: ".agent-spec/bin/c.py" }],
  stats: {},
} as GraphOverview;

const opts: ViewportFilter = {
  lens: "topology", layerFilter: "", langFilter: "", showAllUnlinked: false, showWires: true,
  showAmbiguous: false, capNodes: false, focusId: null, highlightFiles: new Set(),
};

afterEach(cleanup);

describe("invokes edges (H-068)", () => {
  it("draws a script-to-script edge with its own type and keeps its target linked", () => {
    const v = selectViewportGraph(overview, opts);
    expect(v.links.map((l) => l.type).sort()).toEqual(["imports", "invokes"]);
    expect(v.nodes.map((n) => n.id)).toContain("bin/c.py");
  });

  it("hides them when the toggle is off", () => {
    const v = selectViewportGraph(overview, { ...opts, showInvokes: false });
    expect(v.links.map((l) => l.type)).toEqual(["imports"]);
  });

  it("names each edge type in the legend", () => {
    const { getByText } = render(<EdgeLegend types={["imports", "invokes"]} />);
    expect(getByText("runs by path")).toBeTruthy();
    expect(getByText("imports")).toBeTruthy();
  });
});
