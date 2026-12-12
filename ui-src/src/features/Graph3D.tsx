import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import ForceGraph3D, { type ForceGraph3DInstance, type LinkObject, type NodeObject } from "3d-force-graph";
import { edgeEndpointId, layerColor, readThemePalette, type GraphEdge, type GraphLens, type GraphNode } from "./graphTypes";

export type Graph3DHandle = {
  flyTo: (nodeId: string) => void;
  resetView: () => void;
};

type Props = {
  width: number;
  height: number;
  nodes: GraphNode[];
  links: GraphEdge[];
  focusId: string | null;
  directSet: Set<string>;
  haloSet: Set<string>;
  highlightSet: Set<string>;
  lens: GraphLens;
  onSelect: (nodeId: string) => void;
  onUnsupported: (reason: string) => void;
};

function hasWebGL(): boolean {
  try {
    const canvas = document.createElement("canvas");
    return !!(canvas.getContext("webgl2") || canvas.getContext("webgl"));
  } catch {
    return false;
  }
}

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

type FGNode = NodeObject & GraphNode;
type FGLink = LinkObject<FGNode> & GraphEdge;

/** Lazy-loaded WebGL 3D force graph with Z-layer stratification, blast-radius particles, and safe disposal. */
export const Graph3D = forwardRef<Graph3DHandle, Props>(function Graph3D(props, ref) {
  const hostRef = useRef<HTMLDivElement>(null);
  const instRef = useRef<ForceGraph3DInstance | null>(null);
  const latest = useRef(props);
  latest.current = props;

  useImperativeHandle(ref, () => ({
    flyTo(nodeId: string) {
      const g = instRef.current;
      if (!g) return;
      const list = g.graphData().nodes as FGNode[];
      const target = list.find((n) => n.id === nodeId);
      if (!target || target.x === undefined || target.y === undefined || target.z === undefined) return;
      const distance = 120;
      const distRatio = 1 + distance / Math.max(1, Math.hypot(target.x, target.y, target.z));
      const ms = prefersReducedMotion() ? 0 : 650;
      g.cameraPosition(
        { x: target.x * distRatio, y: target.y * distRatio, z: target.z * distRatio },
        { x: target.x, y: target.y, z: target.z },
        ms,
      );
    },
    resetView() {
      instRef.current?.zoomToFit(prefersReducedMotion() ? 0 : 450, 40);
    },
  }));

  useEffect(() => {
    const el = hostRef.current;
    if (!el) return;
    if (!hasWebGL()) {
      latest.current.onUnsupported("WebGL is unavailable in this browser context; switched to 2D.");
      return;
    }

    let instance: ForceGraph3DInstance | null = null;
    try {
      const pal = readThemePalette();
      instance = new ForceGraph3D(el, { controlType: "orbit" })
        .backgroundColor(pal.bg)
        .showNavInfo(false)
        .nodeRelSize(3.2)
        .nodeResolution(12)
        .linkDirectionalArrowLength(3)
        .linkDirectionalArrowRelPos(1)
        .cooldownTicks(110)
        .onNodeClick((n) => {
          if (n?.id) latest.current.onSelect(String(n.id));
        });
      instRef.current = instance;
    } catch (err) {
      latest.current.onUnsupported(err instanceof Error ? err.message : "Could not initialize WebGL.");
      return;
    }

    const obs = new MutationObserver(() => {
      if (!instRef.current) return;
      instRef.current.backgroundColor(readThemePalette().bg);
    });
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });

    return () => {
      obs.disconnect();
      if (instRef.current) {
        try {
          instRef.current.pauseAnimation();
          instRef.current.renderer()?.dispose?.();
          instRef.current._destructor?.();
        } catch {
          // ignore WebGL cleanup failures on teardown
        }
        instRef.current = null;
      }
      el.innerHTML = "";
    };
  }, []);

  useEffect(() => {
    const g = instRef.current;
    if (!g) return;
    g.width(Math.max(200, props.width));
    g.height(Math.max(260, props.height));
  }, [props.width, props.height]);

  useEffect(() => {
    const g = instRef.current;
    if (!g) return;
    const nodes = props.nodes.map((n) => ({ ...n }));
    const links = props.links.map((l) => ({
      ...l,
      source: edgeEndpointId(l.source),
      target: edgeEndpointId(l.target),
    }));
    g.graphData({ nodes, links });
  }, [props.nodes, props.links]);

  useEffect(() => {
    const g = instRef.current;
    if (!g) return;
    const pal = readThemePalette();
    const { focusId, directSet, haloSet, highlightSet } = props;
    const reduced = prefersReducedMotion();

    g.backgroundColor(pal.bg)
      .nodeVal((n) => {
        const node = n as FGNode;
        if (node.id === focusId || highlightSet.has(node.id)) return 6 + Math.min(node.in_degree ?? 0, 10);
        return 1.5 + Math.min(node.in_degree ?? 0, 12);
      })
      .nodeLabel((n) => {
        const node = n as FGNode;
        return `${node.id} · ${node.layer ?? "other"} · ${node.in_degree ?? 0} callers`;
      })
      .nodeColor((n) => {
        const node = n as FGNode;
        if (node.id === focusId) return pal.fg;
        if (highlightSet.has(node.id)) return pal.primary;
        if (directSet.has(node.id)) return pal.danger;
        if (haloSet.has(node.id)) return pal.warning;
        return layerColor(node.layer);
      })
      .linkColor((l) => {
        const link = l as FGLink;
        const s = edgeEndpointId(link.source as string | GraphNode);
        const t = edgeEndpointId(link.target as string | GraphNode);
        if (link.type === "http" || link.type === "message") return pal.accent;
        if (t === focusId || (focusId && directSet.has(s) && haloSet.has(t))) return pal.danger;
        if (highlightSet.has(s) && highlightSet.has(t)) return pal.primary;
        return pal.mutedLink;
      })
      .linkWidth((l) => {
        const link = l as FGLink;
        const s = edgeEndpointId(link.source as string | GraphNode);
        const t = edgeEndpointId(link.target as string | GraphNode);
        if (link.type === "http" || link.type === "message" || t === focusId || (highlightSet.has(s) && highlightSet.has(t))) return 1.6;
        return 0.5;
      })
      .linkDirectionalParticles((l) => {
        if (reduced) return 0;
        const link = l as FGLink;
        const s = edgeEndpointId(link.source as string | GraphNode);
        const t = edgeEndpointId(link.target as string | GraphNode);
        if (link.type === "http" || link.type === "message" || t === focusId || directSet.has(s)) return 2;
        return 0;
      })
      .linkDirectionalParticleSpeed(0.008)
      .linkDirectionalParticleWidth(2.2);
  }, [props.focusId, props.directSet, props.haloSet, props.highlightSet, props.lens]);

  return (
    <div className="relative h-full w-full">
      <div ref={hostRef} role="region" className="h-full w-full" aria-label="Interactive 3D knowledge graph" />
      <div className="pointer-events-none absolute bottom-3 left-3 rounded-md border border-border bg-card/85 px-2.5 py-1 text-[10px] text-muted-foreground backdrop-blur" data-figure-exempt>
        Drag to orbit · Scroll to zoom · Right-drag to pan · Click node to inspect
        {props.lens === "layers" ? " · Z-axis stratified by architectural layer" : ""}
      </div>
    </div>
  );
});

export default Graph3D;
