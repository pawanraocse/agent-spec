import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import ForceGraph3D, { type ForceGraph3DInstance, type LinkObject, type NodeObject } from "3d-force-graph";
import { AmbientLight, DirectionalLight, Vector2 } from "three";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { readThemePalette } from "./graphTypes";
import { register3D } from "../lib/fly3d";

/** H-082: one camera, lighting and bloom setup for every 3D view (knowledge graph, context
 *  galaxy, repo constellation). Bloom only on the dark theme, never with reduced motion. */
export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

export function hasWebGL(): boolean {
  try {
    const canvas = document.createElement("canvas");
    return !!(canvas.getContext("webgl2") || canvas.getContext("webgl"));
  } catch {
    return false;
  }
}

const isDark = () => document.documentElement.classList.contains("dark");

/** Scenes drawn through the post-processing composer. Its render target takes the clear colour
 *  as-is and the output pass sRGB-encodes it, so #0b101b came out #3b475c; these scenes get the
 *  background as its linear value, which encodes back to the palette colour (measured in e2e). */
const viaComposer = new WeakSet<object>();

export function toLinearHex(hex: string): string {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m) return hex;
  const v = parseInt(m[1], 16);
  const lin = (c: number) => {
    const x = c / 255;
    return Math.round(255 * (x <= 0.04045 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4)));
  };
  return "#" + [(v >> 16) & 255, (v >> 8) & 255, v & 255].map((c) => lin(c).toString(16).padStart(2, "0")).join("");
}

/** Set a scene's background to the theme colour, corrected when it renders through the composer. */
export function paintBackground(g: ForceGraph3DInstance) {
  const bg = readThemePalette().bg;
  g.backgroundColor(viaComposer.has(g) ? toLinearHex(bg) : bg);
}

export function applySceneDefaults(g: ForceGraph3DInstance, width: number, height: number): () => void {
  g.showNavInfo(false).cameraPosition({ x: 0, y: 0, z: 320 });
  const sun = new DirectionalLight(0xffffff, 1.4);
  sun.position.set(120, 160, 200);
  g.lights([new AmbientLight(0xffffff, 1.1), sun]);
  let bloom: UnrealBloomPass | null = null;
  try {
    // threshold high enough that only the bright nodes glow, not the dark background
    bloom = new UnrealBloomPass(new Vector2(width, height), 0.7, 0.4, 0.55);
    bloom.enabled = isDark() && !prefersReducedMotion();
    const composer = g.postProcessingComposer();
    composer.addPass(bloom);
    composer.addPass(new OutputPass()); // colour-space conversion the composer skips otherwise
    viaComposer.add(g);
  } catch {
    bloom = null; // a renderer without post-processing still draws the scene
  }
  paintBackground(g);
  const obs = new MutationObserver(() => {
    paintBackground(g);
    if (bloom) bloom.enabled = isDark() && !prefersReducedMotion();
  });
  obs.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => obs.disconnect();
}

export function flyCamera(g: ForceGraph3DInstance, id: string, distance = 90): boolean {
  const target = (g.graphData().nodes as (NodeObject & { id: string })[]).find((n) => n.id === id);
  if (!target || target.x === undefined || target.y === undefined || target.z === undefined) return false;
  const ratio = 1 + distance / Math.max(1, Math.hypot(target.x, target.y, target.z));
  g.cameraPosition({ x: target.x * ratio, y: target.y * ratio, z: target.z * ratio },
    { x: target.x, y: target.y, z: target.z }, prefersReducedMotion() ? 0 : 650);
  return true;
}

export function disposeGraph(g: ForceGraph3DInstance | null, el: HTMLElement | null) {
  if (g) {
    try {
      g.pauseAnimation();
      g.renderer()?.dispose?.();
      (g as unknown as { _destructor?: () => void })._destructor?.();
    } catch {
      // WebGL teardown failures are harmless here
    }
  }
  if (el) el.innerHTML = "";
}

export type SceneNode = { id: string; label: string; val: number; color: string; group?: string };
export type SceneLink = { source: string; target: string; color?: string; width?: number; particles?: number; curvature?: number };
export type Scene3DHandle = { flyTo: (id: string) => void; reset: () => void };

type Props = {
  name: string;               // the view's name in the command palette's fly-to list
  label: string;              // aria label of the canvas region
  nodes: SceneNode[];
  links: SceneLink[];
  height: number;
  onSelect?: (id: string) => void;
  onUnsupported?: (reason: string) => void;
  hint?: string;
};

type N = NodeObject & SceneNode;
type L = LinkObject<N> & SceneLink;

/** A small 3D force scene: colours, sizes and particles come from the caller. */
export const Scene3D = forwardRef<Scene3DHandle, Props>(function Scene3D(props, ref) {
  const host = useRef<HTMLDivElement>(null);
  const inst = useRef<ForceGraph3DInstance | null>(null);
  const latest = useRef(props);
  latest.current = props;
  const needFit = useRef(true);

  useImperativeHandle(ref, () => ({
    flyTo: (id) => { if (inst.current) flyCamera(inst.current, id); },
    reset: () => inst.current?.zoomToFit(prefersReducedMotion() ? 0 : 450, 40),
  }));

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    if (!hasWebGL()) {
      latest.current.onUnsupported?.("WebGL is unavailable in this browser.");
      return;
    }
    let stop = () => {};
    try {
      const width = el.clientWidth || 800;
      const g = new ForceGraph3D(el, { controlType: "orbit" })
        .width(width).height(latest.current.height)
        .nodeRelSize(3.2).nodeResolution(12).nodeOpacity(0.95)
        .cooldownTicks(120)
        .onNodeClick((n) => { if (n?.id) latest.current.onSelect?.(String(n.id)); })
        .onEngineStop(() => { // fit once per new data, after the layout has cooled
          if (needFit.current && g.graphData().nodes.length) { needFit.current = false; g.zoomToFit(prefersReducedMotion() ? 0 : 400, 40); }
        });
      stop = applySceneDefaults(g, width, latest.current.height);
      inst.current = g;
    } catch (err) {
      latest.current.onUnsupported?.(err instanceof Error ? err.message : "Could not start WebGL.");
      return;
    }
    // follow the container's width, so the camera aspect never goes stale (stretched nodes)
    const ro = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => {
      if (inst.current && el.clientWidth) inst.current.width(el.clientWidth);
    });
    ro?.observe(el);
    const unregister = register3D(latest.current.name, () => latest.current.nodes.map((n) => ({ id: n.id, label: n.label })),
      (id) => (inst.current ? flyCamera(inst.current, id) : false));
    return () => { ro?.disconnect(); unregister(); stop(); disposeGraph(inst.current, el); inst.current = null; };
  }, []);

  useEffect(() => {
    const g = inst.current;
    if (!g) return;
    needFit.current = true;
    g.graphData({ nodes: props.nodes.map((n) => ({ ...n })), links: props.links.map((l) => ({ ...l })) })
      .nodeVal((n) => (n as N).val)
      .nodeColor((n) => (n as N).color)
      .nodeLabel((n) => (n as N).label)
      .linkColor((l) => (l as L).color ?? readThemePalette().mutedLink)
      .linkWidth((l) => (l as L).width ?? 0.5)
      .linkCurvature((l) => (l as L).curvature ?? 0)
      .linkDirectionalParticles((l) => (prefersReducedMotion() ? 0 : (l as L).particles ?? 0))
      .linkDirectionalParticleSpeed(0.01)
      .linkDirectionalParticleWidth(2.4);
  }, [props.nodes, props.links]);

  return (
    <div className="relative w-full" style={{ height: props.height }}>
      <div ref={host} role="region" aria-label={props.label} className="h-full w-full overflow-hidden rounded-md" />
      <div className="pointer-events-none absolute bottom-2 left-2 rounded border border-border bg-card/85 px-2 py-0.5 text-[10px] text-muted-foreground backdrop-blur" data-figure-exempt>
        {props.hint ?? "Drag to orbit · scroll to zoom · click a node"} · ⌘K to fly to a node
      </div>
    </div>
  );
});

export default Scene3D;
