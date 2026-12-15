import { lazy, Suspense, useCallback, useMemo, useRef, useState } from "react";
import type { ForceGraphMethods } from "react-force-graph-2d";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { AlertTriangle, Box, Check, Copy, Eye, FolderTree, Layers, LocateFixed, MessageSquareText, Network, RefreshCw, ShieldAlert, SlidersHorizontal, Sparkles, X } from "lucide-react";
import { apiGet, apiPost } from "../api/client";
import { Num } from "../components/Num";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Empty } from "../components/ui/card";
import { cn, copyText, fmtBytes, fmtTokens } from "../lib/utils";
import type { Graph3DHandle } from "./Graph3D";
import { GraphIndexOverview } from "./GraphIndexOverview";
import { GraphSearchBar } from "./GraphSearchBar";
import {
  DEFAULT_NODE_CAP,
  edgeEndpointId,
  layerColor,
  layerKey,
  layerY2D,
  readThemePalette,
  selectViewportGraph,
  type GraphEdge,
  type GraphLens,
  type GraphNode,
  type GraphNodeDetail,
  type GraphOverview,
  type GraphSearchHit,
  type GraphSearchResult,
} from "./graphTypes";
import { Skeleton } from "../components/ui/skeleton";
import { RepoFileTree } from "./RepoFileTree";
import type { MeshRepo } from "./RepoFreshness";

const ForceGraph2D = lazy(() => import("react-force-graph-2d")) as unknown as typeof import("react-force-graph-2d").default;
const Graph3D = lazy(() => import("./Graph3D"));

type ViewTab = "explorer" | "overview";
type InspectorTab = "blast" | "wires" | "symbols";

function detectWebGLSupport(): boolean {
  if (typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent)) return false;
  try {
    const canvas = document.createElement("canvas");
    return !!(canvas.getContext("webgl2") || canvas.getContext("webgl"));
  } catch {
    return false;
  }
}

/** Graphify Index Explorer: interactive 2D/3D force graph, instant search, Task Context Pack simulator, and What & How breakdown. */
const EDGE_LABEL: Record<string, string> = { imports: "imports", invokes: "runs by path", http: "HTTP wire", message: "message wire", imports_ambiguous: "ambiguous import" };

/** One swatch per edge type on the canvas, in the colours the canvas draws them (H-068). */
export function EdgeLegend({ types }: { types: string[] }) {
  if (types.length < 2) return null;
  const pal = readThemePalette();
  const colour = (t: string) => (t === "invokes" ? pal.invoke : t === "http" || t === "message" ? pal.accent : t === "imports_ambiguous" ? pal.warning : pal.fg);
  return (
    <ul className="mb-2 flex flex-wrap gap-3 text-[10px] text-muted-foreground" aria-label="Edge types">
      {[...types].sort().map((t) => (
        <li key={t} className="inline-flex items-center gap-1">
          <span className="h-0.5 w-3 rounded" style={{ background: colour(t), opacity: t === "imports" ? 0.4 : 1 }} aria-hidden />
          {EDGE_LABEL[t] ?? t}
        </li>
      ))}
    </ul>
  );
}

export default function KnowledgeGraph() {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();

  const view: ViewTab = params.get("view") === "overview" ? "overview" : "explorer";
  const paramMode = params.get("mode");
  const [webglOk, setWebglOk] = useState<boolean>(() => detectWebGLSupport());
  const mode: "2d" | "3d" = paramMode === "3d" && webglOk ? "3d" : "2d";
  const lensParam = params.get("lens");
  const lens: GraphLens = lensParam === "layers" || lensParam === "wires" || lensParam === "health" ? lensParam : "topology";
  const focus = params.get("file") || null;
  const explainParam = params.get("explain") || null;
  const depth = Math.max(1, Math.min(5, Number(params.get("depth") || 3) || 3));

  const [layerFilter, setLayerFilter] = useState("");
  const [langFilter, setLangFilter] = useState("");
  const [showAllUnlinked, setShowAllUnlinked] = useState(false);
  const [showWires, setShowWires] = useState(true);
  const [showAmbiguous, setShowAmbiguous] = useState(false);
  const [showInvokes, setShowInvokes] = useState(true);
  const [capNodes, setCapNodes] = useState(true);
  const [showTree, setShowTree] = useState<boolean>(() => typeof window === "undefined" || window.innerWidth >= 1024);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [quickPath, setQuickPath] = useState("");
  const [storyDismissed, setStoryDismissed] = useState<boolean>(() => {
    try {
      return localStorage.getItem("aspec-index-story-dismissed") === "1";
    } catch {
      return false;
    }
  });
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("blast");
  const [symbolFilter, setSymbolFilter] = useState("");
  const [selectedSymbolId, setSelectedSymbolId] = useState<string | null>(null);
  const [contextResult, setContextResult] = useState<GraphSearchResult | null>(null);
  const [webglNote, setWebglNote] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const patchParams = useCallback(
    (patch: Record<string, string | null>) => {
      setParams((cur) => {
        const next = new URLSearchParams(cur);
        for (const [k, v] of Object.entries(patch)) {
          if (v === null || v === "") next.delete(k);
          else next.set(k, v);
        }
        return next;
      }, { replace: true });
    },
    [setParams],
  );

  const graph = useQuery({
    queryKey: ["graph"],
    queryFn: () => apiGet<GraphOverview>("/api/graph?include=all"),
  });

  const nodeDetail = useQuery({
    queryKey: ["graph-node", focus, depth],
    enabled: !!focus && graph.data?.built !== false,
    queryFn: () => apiGet<GraphNodeDetail>(`/api/graph/node?file=${encodeURIComponent(focus!)}&depth=${depth}`),
  });

  const searchRepos = useQuery({
    queryKey: ["search-repos"],
    enabled: view === "overview",
    queryFn: () => apiGet<{ repos: MeshRepo[] }>("/api/search/repos"),
  });

  const searchIndex = useQuery({
    queryKey: ["search-index-status"],
    enabled: view === "overview",
    queryFn: () => apiGet<{ by_kind?: Record<string, { chunks: number }> }>("/api/index"),
  });

  const rebuild = useMutation({
    mutationFn: () => apiPost<{ ok: boolean; error?: string }>("/api/index-health", { action: "rebuild-graph" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["graph"] });
      qc.invalidateQueries({ queryKey: ["graph-node"] });
      qc.invalidateQueries({ queryKey: ["graph-search"] });
      qc.invalidateQueries({ queryKey: ["health"] });
      qc.invalidateQueries({ queryKey: ["status_bar"] });
    },
  });

  const fg2d = useRef<ForceGraphMethods<GraphNode, GraphEdge> | undefined>(undefined);
  const fg3d = useRef<Graph3DHandle | null>(null);
  const [size, setSize] = useState({ w: 820, h: 560 });
  // A callback ref: the canvas box mounts only once the graph has loaded, so an effect keyed on
  // `view` ran while it was still null and the canvas kept its 820x560 default.
  const roRef = useRef<ResizeObserver | null>(null);
  const boxRef = useCallback((el: HTMLDivElement | null) => {
    roRef.current?.disconnect();
    roRef.current = null;
    if (!el) return;
    const update = () => setSize({ w: Math.max(300, el.clientWidth), h: Math.max(360, el.clientHeight) });
    update();
    roRef.current = new ResizeObserver(update);
    roRef.current.observe(el);
  }, []);

  const highlightFiles = useMemo(() => {
    const set = new Set<string>();
    for (const f of contextResult?.context_files ?? []) {
      if (f.file) set.add(f.file);
    }
    return set;
  }, [contextResult]);

  const rawViewport = useMemo(
    () =>
      selectViewportGraph(graph.data, {
        lens,
        layerFilter,
        langFilter,
        showAllUnlinked,
        showWires,
        showAmbiguous,
        showInvokes,
        capNodes,
        focusId: focus,
        highlightFiles,
      }),
    [graph.data, lens, layerFilter, langFilter, showAllUnlinked, showWires, showAmbiguous, showInvokes, capNodes, focus, highlightFiles],
  );

  // Keep node/link array references stable when selection changes don't alter topology,
  // so clicking a visible node does not restart the 2D/3D force simulation.
  const prevTopoRef = useRef<{ sig: string; nodes: GraphNode[]; links: GraphEdge[] } | null>(null);
  const viewport = useMemo(() => {
    const nodeSig = rawViewport.nodes.map((n) => `${n.id}:${n.fz ?? ""}`).join("\0");
    const linkSig = rawViewport.links.map((l) => `${edgeEndpointId(l.source)}>${edgeEndpointId(l.target)}:${l.type ?? ""}`).join("\0");
    const sig = `${nodeSig}|${linkSig}`;
    if (prevTopoRef.current && prevTopoRef.current.sig === sig) {
      return { ...rawViewport, nodes: prevTopoRef.current.nodes, links: prevTopoRef.current.links };
    }
    prevTopoRef.current = { sig, nodes: rawViewport.nodes, links: rawViewport.links };
    return rawViewport;
  }, [rawViewport]);

  const graphData2d = useMemo(
    () => ({
      nodes: viewport.nodes.map((n) => ({
        ...n,
        fy: lens === "layers" ? layerY2D(n.layer) : undefined,
      })),
      links: viewport.links,
    }),
    [viewport.nodes, viewport.links, lens],
  );

  const directSet = useMemo(() => new Set(nodeDetail.data?.direct_dependents ?? []), [nodeDetail.data]);
  const haloSet = useMemo(() => new Set(nodeDetail.data?.blast_files ?? []), [nodeDetail.data]);

  const flyToNode = useCallback(
    (id: string) => {
      if (mode === "3d" && fg3d.current) {
        fg3d.current.flyTo(id);
        return;
      }
      const hit = viewport.nodes.find((n) => n.id === id);
      if (hit && fg2d.current && hit.x !== undefined && hit.y !== undefined) {
        fg2d.current.centerAt(hit.x, hit.y, 500);
        fg2d.current.zoom(1.8, 500);
      }
    },
    [mode, viewport.nodes],
  );

  const selectFile = useCallback(
    (fileId: string, nextLens?: GraphLens) => {
      setSelectedSymbolId(null);
      setSymbolFilter("");
      patchParams({
        view: "explorer",
        file: fileId,
        ...(nextLens ? { lens: nextLens } : {}),
      });
      setTimeout(() => flyToNode(fileId), 80);
    },
    [patchParams, flyToNode],
  );

  const handleSearchSelect = useCallback(
    (hit: GraphSearchHit) => {
      if (!hit.file) return;
      patchParams({ view: "explorer", file: hit.file });
      if (hit.kind === "symbol") {
        setInspectorTab("symbols");
        setSelectedSymbolId(hit.id);
        setSymbolFilter(hit.label);
      } else if (hit.kind === "endpoint" || hit.kind === "topic") {
        setInspectorTab("wires");
        setSelectedSymbolId(null);
      } else {
        setInspectorTab("blast");
        setSelectedSymbolId(null);
      }
      setTimeout(() => flyToNode(hit.file), 90);
    },
    [patchParams, flyToNode],
  );

  const copyWithFeedback = (key: string, text: string) => {
    copyText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 1500);
  };

  const layersAvailable = useMemo(
    () => Object.keys(graph.data?.stats?.layers ?? {}).map((l) => (l === "unknown" ? "other" : l)),
    [graph.data],
  );
  const langsAvailable = useMemo(() => Object.keys(graph.data?.stats?.languages ?? {}), [graph.data]);
  const hotNodes = useMemo(
    () => [...(graph.data?.nodes ?? [])].filter((n) => n.in_degree > 0).sort((a, b) => b.in_degree - a.in_degree).slice(0, 12),
    [graph.data],
  );
  const unlinkedCount = useMemo(
    () => (graph.data?.nodes ?? []).filter((n) => n.in_degree === 0 && (n.out_degree ?? 0) === 0).length,
    [graph.data],
  );

  const pal = readThemePalette();
  const state = graph.data?.state ?? graph.data?.pipeline?.state;
  const isEmpty = graph.data && graph.data.built === false && (graph.data.nodes?.length ?? 0) === 0;

  if (graph.isLoading) {
    return <Skeleton lines={3} block label="Loading Graphify index" className="p-6" />;
  }
  if (graph.isError) {
    return (
      <Empty
        title="Could not load Graphify index"
        hint="Check that the dashboard server can read .agent-spec/graph/knowledge-graph.json."
        action={<Button size="sm" onClick={() => graph.refetch()}>Retry</Button>}
      />
    );
  }
  if (isEmpty) {
    return (
      <Empty
        title="Graphify index is not built yet"
        hint="Build the structural knowledge graph to explore dependencies, symbol callers, HTTP/topic wires, and token savings."
        action={
          <Button size="sm" disabled={rebuild.isPending} onClick={() => rebuild.mutate()}>
            <RefreshCw size={13} className={rebuild.isPending ? "animate-spin" : ""} aria-hidden />
            {rebuild.isPending ? "Building index…" : "Build Graphify Index"}
          </Button>
        }
      />
    );
  }

  const d = graph.data!;
  const detail = nodeDetail.data;
  const filteredSymbols = (detail?.symbols ?? []).filter((s) =>
    !symbolFilter || s.name.toLowerCase().includes(symbolFilter.toLowerCase()),
  );
  const totalSearchChunks = searchIndex.data?.by_kind
    ? Object.values(searchIndex.data.by_kind).reduce((sum, item) => sum + (item.chunks ?? 0), 0)
    : null;
  const activeFilterCount =
    Number(Boolean(layerFilter)) + Number(Boolean(langFilter)) + Number(showAllUnlinked) + Number(!showWires) + Number(!showInvokes) + Number(showAmbiguous) + Number(!capNodes);

  const dismissStory = () => {
    setStoryDismissed(true);
    try { localStorage.setItem("aspec-index-story-dismissed", "1"); } catch { /* ignore */ }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Top Bar */}
      <div className="relative flex flex-wrap items-center gap-2 border-b border-border bg-card/60 px-4 py-2 text-xs">
        <div className="inline-flex rounded-md border border-border bg-muted/40 p-0.5" role="tablist" aria-label="Graphify view">
          <button
            type="button"
            role="tab"
            aria-selected={view === "explorer"}
            onClick={() => patchParams({ view: null })}
            className={cn("rounded px-2.5 py-1 text-xs font-medium", view === "explorer" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}
          >
            Explorer
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={view === "overview"}
            onClick={() => patchParams({ view: "overview" })}
            className={cn("rounded px-2.5 py-1 text-xs font-medium", view === "overview" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}
          >
            What &amp; How It&apos;s Indexed
          </button>
        </div>

        {view === "explorer" ? (
          <button
            type="button"
            aria-pressed={showTree}
            onClick={() => setShowTree((v) => !v)}
            title="Toggle repository file tree"
            className={cn(
              "inline-flex h-7 items-center gap-1 rounded-md border px-2 text-xs",
              showTree ? "border-primary/40 bg-primary/10 text-primary" : "border-border text-muted-foreground hover:bg-muted hover:text-foreground",
            )}
          >
            <FolderTree size={12} aria-hidden />
            <span className="hidden sm:inline">Files</span>
          </button>
        ) : null}

        <GraphSearchBar
          nodes={d.nodes}
          onSelectHit={handleSearchSelect}
          onContextResult={setContextResult}
          explainQuery={explainParam}
          onExplainCommit={(q) => patchParams({ view: "explorer", explain: q })}
        />

        {view === "explorer" ? (
          <>
            <div className="inline-flex rounded-md border border-border bg-muted/40 p-0.5" role="group" aria-label="Render dimension">
              <button
                type="button"
                data-figure-exempt
                title="Map (2D): navigate, blast radius, and Explain highlights"
                onClick={() => patchParams({ mode: "2d" })}
                className={cn("rounded px-2 py-1 text-[11px] font-medium", mode === "2d" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}
              >
                Map (2D)
              </button>
              <button
                type="button"
                data-figure-exempt
                disabled={!webglOk}
                title={webglOk ? "Space (3D): architecture in space with Z-layers and glowing wires" : "WebGL unavailable in this browser"}
                onClick={() => { setWebglNote(null); patchParams({ mode: "3d" }); }}
                className={cn("inline-flex items-center gap-1 rounded px-2 py-1 text-[11px] font-medium disabled:opacity-40", mode === "3d" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}
              >
                <Box size={11} aria-hidden />Space (3D)
              </button>
            </div>

            <select
              aria-label="Graph visual lens"
              value={lens}
              onChange={(e) => patchParams({ lens: e.target.value === "topology" ? null : e.target.value })}
              className="h-7 rounded-md border border-border bg-background px-2 text-xs"
            >
              <option value="topology">Lens: Topology</option>
              <option value="layers">Lens: Layer Stack</option>
              <option value="wires">Lens: Integration Wires</option>
              <option value="health">Lens: Health &amp; Hotspots</option>
            </select>

            <div className="relative">
              <button
                type="button"
                aria-expanded={filtersOpen}
                onClick={() => setFiltersOpen((o) => !o)}
                className={cn(
                  "inline-flex h-7 items-center gap-1 rounded-md border px-2 text-xs",
                  activeFilterCount > 0 ? "border-primary/40 bg-primary/10 text-primary" : "border-border hover:bg-muted",
                )}
              >
                <SlidersHorizontal size={12} aria-hidden />
                <span>Filters</span>
                {activeFilterCount > 0 ? (
                  <span className="rounded bg-primary/20 px-1 text-[10px] font-semibold">
                    <Num p="measured">{activeFilterCount}</Num>
                  </span>
                ) : null}
              </button>
              {filtersOpen ? (
                <div className="absolute right-0 top-full z-30 mt-1 w-64 space-y-2.5 rounded-lg border border-border bg-card p-3 text-xs shadow-xl">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold">Graph filters</span>
                    <button type="button" aria-label="Close filters" onClick={() => setFiltersOpen(false)} className="text-muted-foreground hover:text-foreground">
                      <X size={12} aria-hidden />
                    </button>
                  </div>
                  {layersAvailable.length > 1 ? (
                    <label className="block space-y-1">
                      <span className="text-[11px] text-muted-foreground">Layer</span>
                      <select aria-label="Filter by architectural layer" value={layerFilter} onChange={(e) => setLayerFilter(e.target.value)} className="h-7 w-full rounded border border-border bg-background px-2 text-xs">
                        <option value="">All layers</option>
                        {Array.from(new Set(layersAvailable)).map((l) => <option key={l} value={l}>{l}</option>)}
                      </select>
                    </label>
                  ) : null}
                  {langsAvailable.length > 1 ? (
                    <label className="block space-y-1">
                      <span className="text-[11px] text-muted-foreground">Language</span>
                      <select aria-label="Filter by language" value={langFilter} onChange={(e) => setLangFilter(e.target.value)} className="h-7 w-full rounded border border-border bg-background px-2 text-xs">
                        <option value="">All languages</option>
                        {langsAvailable.map((l) => <option key={l} value={l}>{l}</option>)}
                      </select>
                    </label>
                  ) : null}
                  <div className="space-y-1.5 border-t border-border pt-2">
                    {d.nodes.length > DEFAULT_NODE_CAP ? (
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={capNodes} onChange={(e) => setCapNodes(e.target.checked)} />
                        <span>Cap to top <Num p="measured">{DEFAULT_NODE_CAP}</Num> hubs</span>
                      </label>
                    ) : null}
                    {unlinkedCount > 0 ? (
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={showAllUnlinked} onChange={(e) => setShowAllUnlinked(e.target.checked)} />
                        <span>Show <Num p="measured">{unlinkedCount}</Num> unlinked files</span>
                      </label>
                    ) : null}
                    {(d.integration_edges?.length ?? 0) > 0 ? (
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={showWires} onChange={(e) => setShowWires(e.target.checked)} />
                        <span>Integration wires (<Num p="measured">{d.integration_edges?.length ?? 0}</Num>)</span>
                      </label>
                    ) : null}
                    {(d.invoke_edges?.length ?? 0) > 0 ? (
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={showInvokes} onChange={(e) => setShowInvokes(e.target.checked)} />
                        <span>Runs by path (<Num p="measured">{d.invoke_edges?.length ?? 0}</Num>)</span>
                      </label>
                    ) : null}
                    {(d.ambiguous_edges?.length ?? 0) > 0 ? (
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={showAmbiguous} onChange={(e) => setShowAmbiguous(e.target.checked)} />
                        <span>Ambiguous imports (<Num p="measured">{d.ambiguous_edges?.length ?? 0}</Num>)</span>
                      </label>
                    ) : null}
                  </div>
                </div>
              ) : null}
            </div>

            <button
              type="button"
              title="Fit graph to view"
              onClick={() => (mode === "3d" ? fg3d.current?.resetView() : fg2d.current?.zoomToFit(400, 32))}
              className="inline-flex h-7 items-center gap-1 rounded-md border border-border px-2 text-xs hover:bg-muted"
            >
              <LocateFixed size={12} aria-hidden /> Fit
            </button>
          </>
        ) : null}
      </div>

      {/* Dismissible 1-line first-visit orientation strip */}
      {view === "explorer" && !storyDismissed ? (
        <div className="flex items-center justify-between gap-3 border-b border-border bg-muted/30 px-4 py-1.5 text-[11px] text-muted-foreground">
          <span>
            <strong className="text-foreground">Graphify Index:</strong> Codebase → structural graph → measured token packs. Pick a file, switch to <b>Explain</b>, or open <b>What &amp; How</b> for operator CLI.
          </span>
          <button type="button" onClick={dismissStory} className="shrink-0 text-muted-foreground hover:text-foreground">
            Dismiss
          </button>
        </div>
      ) : null}

      {/* Freshness / WebGL status banners */}
      {state && state !== "current" ? (
        <div role="status" className="flex flex-wrap items-center justify-between gap-2 border-b border-warning/30 bg-warning/10 px-4 py-1.5 text-xs text-warning">
          <span className="inline-flex items-center gap-1.5">
            <AlertTriangle size={13} aria-hidden />
            {state === "behind" ? "Graph is older than HEAD; new commits are not reflected yet." : `Graph status: ${state}${d.error ? ` — ${d.error}` : ""}`}
          </span>
          <button type="button" disabled={rebuild.isPending} onClick={() => rebuild.mutate()} className="font-medium underline hover:opacity-80">
            {rebuild.isPending ? "Rebuilding…" : "Rebuild now"}
          </button>
        </div>
      ) : null}
      {webglNote ? (
        <div role="status" className="border-b border-border bg-muted/40 px-4 py-1 text-[11px] text-muted-foreground">
          {webglNote}
        </div>
      ) : null}

      {view === "overview" ? (
        <GraphIndexOverview
          data={d}
          rebuilding={rebuild.isPending}
          onRebuild={() => rebuild.mutate()}
          onInspectFile={(fid, nextLens) => selectFile(fid, nextLens)}
          repos={searchRepos.data?.repos}
          searchChunks={totalSearchChunks}
        />
      ) : (
        <div className={cn("grid min-h-0 flex-1 grid-cols-1", showTree ? "lg:grid-cols-[240px_1fr_360px]" : "lg:grid-cols-[1fr_360px]")}>
          {showTree ? (
            <RepoFileTree nodes={d.nodes} selectedFile={focus} onSelectFile={(fid) => selectFile(fid)} />
          ) : null}
          {/* Interactive 2D / 3D Canvas */}
          <div ref={boxRef} className="relative min-h-[420px] overflow-hidden bg-background">
            {/* Compact bottom-right status pill */}
            <div className="pointer-events-none absolute bottom-3 right-3 z-10 flex items-center gap-2 rounded-md border border-border bg-card/85 px-2.5 py-1 text-[10px] text-muted-foreground backdrop-blur">
              <span>
                <Num p="measured">{viewport.nodes.length}</Num> / <Num p="measured">{d.nodes.length}</Num> files ·{" "}
                <Num p="measured">{viewport.links.length}</Num> edges
              </span>
              {viewport.capped ? <span className="text-primary">(top hubs)</span> : null}
            </div>

            {mode === "3d" ? (
              <Suspense fallback={<p className="p-6 text-xs text-muted-foreground" data-figure-exempt>Initializing 3D renderer…</p>}>
                <Graph3D
                  ref={fg3d}
                  width={size.w}
                  height={size.h}
                  nodes={viewport.nodes}
                  links={viewport.links}
                  focusId={focus}
                  directSet={directSet}
                  haloSet={haloSet}
                  highlightSet={highlightFiles}
                  lens={lens}
                  onSelect={(id) => selectFile(id)}
                  onUnsupported={(reason) => {
                    setWebglOk(false);
                    setWebglNote(reason);
                    patchParams({ mode: "2d" });
                  }}
                />
              </Suspense>
            ) : (
              <Suspense fallback={<p className="p-6 text-xs text-muted-foreground" data-figure-exempt>Initializing 2D renderer…</p>}>
                <ForceGraph2D
                  ref={fg2d}
                  width={size.w}
                  height={size.h}
                  graphData={graphData2d}
                  backgroundColor={pal.bg}
                  nodeRelSize={3.2}
                  nodeVal={(n) => (n.id === focus || highlightFiles.has(n.id) ? 5 + Math.min(n.in_degree, 10) : 1 + Math.min(n.in_degree, 12))}
                  nodeLabel={(n) => `${n.id} · ${layerKey(n.layer)} · ${n.in_degree} dependents`}
                  nodeColor={(n) => {
                    if (n.id === focus) return pal.fg;
                    if (highlightFiles.has(n.id)) return pal.primary;
                    if (directSet.has(n.id)) return pal.danger;
                    if (haloSet.has(n.id)) return pal.warning;
                    const hasFocusOrExplain = !!focus || highlightFiles.size > 0;
                    return hasFocusOrExplain ? "rgba(148, 163, 184, 0.22)" : layerColor(n.layer);
                  }}
                  linkColor={(l) => {
                    const s = edgeEndpointId(l.source);
                    const t = edgeEndpointId(l.target);
                    if (l.type === "http" || l.type === "message") return pal.accent;
                    if (l.type === "imports_ambiguous") return pal.warning;
                    if (l.type === "invokes") return pal.invoke;
                    if (t === focus || (focus && directSet.has(s))) return pal.danger;
                    if (highlightFiles.has(s) && highlightFiles.has(t)) return pal.primary;
                    return pal.mutedLink;
                  }}
                  linkDirectionalArrowLength={2.5}
                  cooldownTicks={120}
                  onNodeClick={(n) => selectFile(n.id)}
                />
                <div className="pointer-events-none absolute bottom-3 left-3 rounded-md border border-border bg-card/85 px-2.5 py-1 text-[10px] text-muted-foreground backdrop-blur" data-figure-exempt>
                  Map (2D) · {lens === "layers" ? "Vertical layer bands" : focus ? "Focus blast radius · non-halo dimmed" : "Click node for blast radius"}
                </div>
              </Suspense>
            )}
          </div>

          {/* Right Inspector Drawer */}
          <aside className="scrollbar-thin overflow-auto border-t border-border bg-card/40 p-4 text-xs lg:border-l lg:border-t-0">
            {/* Explain Panel (Kofler-style deterministic context pack) */}
            {contextResult ? (
              <div className="mb-4 rounded-lg border border-accent/40 bg-accent/5 p-3 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-accent">
                    <Sparkles size={13} aria-hidden />
                    Explain: {contextResult.query}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setContextResult(null);
                      patchParams({ explain: null });
                    }}
                    className="text-[11px] text-muted-foreground hover:text-foreground"
                  >
                    Dismiss
                  </button>
                </div>
                {contextResult.token_proof ? (
                  <div className="space-y-1.5 rounded border border-border bg-card p-2.5">
                    <div className="flex items-baseline justify-between">
                      <span className="text-[11px] text-muted-foreground">Context compression</span>
                      <span className="text-sm font-semibold text-success">
                        <Num p="measured">{contextResult.token_proof.reduction_pct}</Num>% saved
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-[11px]">
                      <div>
                        <p className="text-muted-foreground">Graphify sends</p>
                        <p className="font-semibold text-foreground">
                          <Num p="measured">{fmtBytes(contextResult.token_proof.graphify_bytes)}</Num>{" "}
                          <span className="font-normal text-muted-foreground">(~<Num p="estimated">{fmtTokens(contextResult.token_proof.graphify_tokens_est)}</Num> tok)</span>
                        </p>
                      </div>
                      <div>
                        <p className="text-muted-foreground">Raw file reads</p>
                        <p className="font-semibold text-foreground">
                          <Num p="measured">{fmtBytes(contextResult.token_proof.raw_bytes)}</Num>{" "}
                          <span className="font-normal text-muted-foreground">(~<Num p="estimated">{fmtTokens(contextResult.token_proof.raw_tokens_est)}</Num> tok)</span>
                        </p>
                      </div>
                    </div>
                  </div>
                ) : null}
                {contextResult.pack_text ? (
                  <pre className="scrollbar-thin max-h-48 overflow-auto rounded border border-border bg-background p-2 font-mono text-[10px] leading-relaxed text-foreground">
                    {contextResult.pack_text}
                  </pre>
                ) : null}
                {(contextResult.edges?.length ?? 0) > 0 ? (
                  <div className="space-y-1">
                    <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
                      Structural edges (<Num p="measured">{contextResult.edges!.length}</Num>)
                    </p>
                    <ul className="scrollbar-thin max-h-32 overflow-auto space-y-1 font-mono text-[10px]">
                      {contextResult.edges!.map((e, idx) => (
                        <li key={idx} className="flex items-center justify-between gap-1.5 rounded border border-border bg-card px-2 py-1">
                          <span className="truncate">
                            {e.source.split("/").pop()} → {e.target.split("/").pop()}
                            {e.symbol ? ` (${e.symbol}${e.line ? `:${e.line}` : ""})` : ""}
                          </span>
                          <Badge tone={e.confidence === "extracted" ? "success" : "neutral"} className="shrink-0">
                            {e.confidence ?? "extracted"}
                          </Badge>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                <div className="flex flex-wrap gap-1.5">
                  {contextResult.pack_text ? (
                    <Button size="sm" variant="outline" onClick={() => copyWithFeedback("ctx-pack", contextResult.pack_text!)}>
                      {copiedKey === "ctx-pack" ? <Check size={11} aria-hidden /> : <Copy size={11} aria-hidden />}
                      {copiedKey === "ctx-pack" ? "Copied pack" : "Copy pack"}
                    </Button>
                  ) : null}
                  {contextResult.cli_command ? (
                    <Button size="sm" variant="outline" onClick={() => copyWithFeedback("ctx-cli", contextResult.cli_command!)}>
                      {copiedKey === "ctx-cli" ? <Check size={11} aria-hidden /> : <Copy size={11} aria-hidden />}
                      {copiedKey === "ctx-cli" ? "Copied CLI" : "Copy CLI"}
                    </Button>
                  ) : null}
                  {contextResult.console_prompt ? (
                    <Link
                      to={`/console?prompt=${encodeURIComponent(contextResult.console_prompt)}`}
                      className="inline-flex h-7 items-center gap-1 rounded-md border border-border px-2.5 text-xs font-medium hover:bg-muted"
                    >
                      <MessageSquareText size={11} aria-hidden /> Run in Console
                    </Link>
                  ) : null}
                </div>
                <ul className="space-y-1 font-mono text-[11px]">
                  {(contextResult.context_files ?? []).map((cf) => (
                    <li key={cf.id} className="flex items-center gap-1.5">
                      <Badge tone={cf.reason === "match" ? "success" : "neutral"}>{cf.reason}</Badge>
                      <button type="button" onClick={() => selectFile(cf.file)} className="truncate text-left hover:text-primary hover:underline">
                        {cf.file}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {/* Edge legend: one swatch per edge type drawn */}
            <EdgeLegend types={Array.from(new Set(viewport.links.map((l) => l.type ?? "imports")))} />

            {focus && detail ? (
              <div className="space-y-4">
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-[10px] uppercase tracking-wide text-muted-foreground">Selected file</p>
                      <p className="mt-0.5 break-all font-mono font-semibold text-foreground">{detail.node.id}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => patchParams({ file: null })}
                      className="shrink-0 text-[11px] text-muted-foreground hover:text-foreground"
                    >
                      Clear
                    </button>
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {detail.node.lang ? <Badge tone="primary">{detail.node.lang}</Badge> : null}
                    <Badge>{layerKey(detail.node.layer)}</Badge>
                    {detail.node.service ? <Badge tone="accent">{detail.node.service}</Badge> : null}
                    <Badge tone="neutral"><Num p="measured">{fmtBytes(detail.node.bytes)}</Num></Badge>
                  </div>
                </div>

                {/* Live Token Proof Card for Selected Node */}
                <div className="rounded-lg border border-border bg-card p-3 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                      Token proof (blast depth <Num p="measured">{depth}</Num>)
                    </span>
                    <span className="font-semibold text-success">
                      <Num p="measured">{detail.token_proof.reduction_pct}</Num>% saved
                    </span>
                  </div>
                  <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full rounded-full bg-success"
                      style={{ width: `${Math.max(4, Math.min(100, detail.token_proof.reduction_pct))}%` }}
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2 text-[11px]">
                    <div>
                      <p className="text-muted-foreground">Graphify summary</p>
                      <p className="font-medium text-foreground">
                        <Num p="measured">{fmtBytes(detail.token_proof.graphify_bytes)}</Num> (~<Num p="estimated">{fmtTokens(detail.token_proof.graphify_tokens_est)}</Num> tok)
                      </p>
                    </div>
                    <div>
                      <p className="text-muted-foreground">Raw <Num p="measured">{detail.token_proof.files_in_scope}</Num> files</p>
                      <p className="font-medium text-foreground">
                        <Num p="measured">{fmtBytes(detail.token_proof.blast_raw_bytes)}</Num> (~<Num p="estimated">{fmtTokens(detail.token_proof.naive_tokens_est)}</Num> tok)
                      </p>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    <Button size="sm" variant="outline" onClick={() => copyWithFeedback("node-cli", detail.cli_command)}>
                      {copiedKey === "node-cli" ? <Check size={11} aria-hidden /> : <Copy size={11} aria-hidden />}
                      {copiedKey === "node-cli" ? "Copied CLI" : "Copy CLI"}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        const base = detail.node.id.split("/").pop() || detail.node.id;
                        const syms = detail.symbols.slice(0, 3).map((s) => s.name).join(" ");
                        patchParams({ view: "explorer", explain: [base, syms].filter(Boolean).join(" ") });
                      }}
                    >
                      <Sparkles size={11} aria-hidden /> Explain connections
                    </Button>
                    <Link
                      to={`/console?prompt=${encodeURIComponent(`Explain the callers and blast radius of ${detail.node.id}`)}`}
                      className="inline-flex h-7 items-center gap-1 rounded-md border border-border px-2 text-[11px] hover:bg-muted"
                    >
                      <MessageSquareText size={11} aria-hidden /> Run in Console
                    </Link>
                  </div>
                </div>

                {/* Blast Depth Selector & Inspector Sub-tabs */}
                <div className="flex items-center justify-between border-b border-border pb-2">
                  <div className="flex gap-1">
                    {(
                      [
                        ["blast", `Blast (${detail.transitive_count})`],
                        ["wires", `Imports (${detail.imports.length + detail.integration.length})`],
                        ["symbols", `Symbols (${detail.symbols.length})`],
                      ] as const
                    ).map(([id, lbl]) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => setInspectorTab(id)}
                        className={cn(
                          "rounded px-2 py-1 text-[11px] font-medium",
                          inspectorTab === id ? "bg-primary/15 text-primary" : "text-muted-foreground hover:bg-muted",
                        )}
                      >
                        <span data-figure-exempt>{lbl}</span>
                      </button>
                    ))}
                  </div>
                  <label className="flex items-center gap-1 text-[10px] text-muted-foreground">
                    Depth
                    <select
                      aria-label="Blast radius depth"
                      data-figure-exempt
                      value={depth}
                      onChange={(e) => patchParams({ depth: e.target.value })}
                      className="rounded border border-border bg-background px-1 py-0.5 text-[11px] text-foreground"
                    >
                      {[1, 2, 3, 4, 5].map((lvl) => (
                        <option key={lvl} value={lvl}>{lvl}</option>
                      ))}
                    </select>
                  </label>
                </div>

                {inspectorTab === "blast" ? (
                  <div className="space-y-3">
                    <div>
                      <p className="text-[10px] uppercase tracking-wide text-danger">
                        Direct callers (<Num p="measured">{detail.direct_dependents.length}</Num>)
                      </p>
                      {detail.direct_dependents.length === 0 ? (
                        <p className="mt-1 text-muted-foreground">None — safe to edit in isolation or entry point.</p>
                      ) : (
                        <ul className="mt-1 space-y-1 font-mono text-[11px]">
                          {detail.direct_dependents.map((dep) => (
                            <li key={dep}>
                              <button type="button" className="text-left hover:text-primary hover:underline" onClick={() => selectFile(dep)}>
                                {dep}
                              </button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                    {detail.transitive_count > detail.direct_dependents.length ? (
                      <div>
                        <p className="text-[10px] uppercase tracking-wide text-warning">
                          Transitive blast (<Num p="measured">{detail.transitive_count}</Num> total)
                        </p>
                        <ul className="mt-1 max-h-48 overflow-auto space-y-0.5 font-mono text-[11px]">
                          {detail.blast_files
                            .filter((b) => !directSet.has(b))
                            .map((b) => (
                              <li key={b}>
                                <button type="button" className="text-left text-muted-foreground hover:text-primary hover:underline" onClick={() => selectFile(b)}>
                                  {b}
                                </button>
                              </li>
                            ))}
                        </ul>
                      </div>
                    ) : null}
                  </div>
                ) : inspectorTab === "wires" ? (
                  <div className="space-y-3">
                    <div>
                      <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
                        Internal imports (<Num p="measured">{detail.imports.length}</Num>)
                      </p>
                      <ul className="mt-1 space-y-0.5 font-mono text-[11px]">
                        {detail.imports.length === 0 ? <li className="text-muted-foreground">(none)</li> : detail.imports.map((imp) => (
                          <li key={imp}>
                            <button type="button" className="text-left hover:text-primary hover:underline" onClick={() => selectFile(imp)}>
                              → {imp}
                            </button>
                          </li>
                        ))}
                      </ul>
                    </div>
                    {detail.integration.length > 0 ? (
                      <div>
                        <p className="text-[10px] uppercase tracking-wide text-accent">
                          Integration wires (<Num p="measured">{detail.integration.length}</Num>)
                        </p>
                        <ul className="mt-1 space-y-1 font-mono text-[11px]">
                          {detail.integration.map((w, i) => (
                            <li key={i} className="rounded border border-border px-2 py-1">
                              <Badge tone={w.type === "http" ? "primary" : "accent"}>{w.type}</Badge>{" "}
                              {w.direction === "outgoing" ? "→" : "←"}{" "}
                              <button type="button" className="hover:text-primary hover:underline" onClick={() => selectFile(w.other, "wires")}>
                                {w.other}
                              </button>
                              {w.detail ? <p className="text-[10px] text-muted-foreground">{w.detail}</p> : null}
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                    {detail.ambiguous.length > 0 ? (
                      <div>
                        <p className="inline-flex items-center gap-1 text-[10px] uppercase tracking-wide text-warning">
                          <ShieldAlert size={11} aria-hidden /> Ambiguous imports (<Num p="measured">{detail.ambiguous.length}</Num>)
                        </p>
                        <ul className="mt-1 space-y-0.5 font-mono text-[11px] text-muted-foreground">
                          {detail.ambiguous.map((a, i) => (
                            <li key={i}>{a.direction === "outgoing" ? "→" : "←"} {a.other} ({a.detail})</li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    <input
                      value={symbolFilter}
                      onChange={(e) => setSymbolFilter(e.target.value)}
                      placeholder="Filter symbols in this file…"
                      aria-label="Filter symbols in this file"
                      className="h-7 w-full rounded border border-border bg-background px-2 font-mono text-[11px] outline-none focus:ring-1 focus:ring-ring"
                    />
                    {filteredSymbols.length === 0 ? (
                      <p className="text-muted-foreground">No symbols extracted in this file.</p>
                    ) : (
                      <ul className="space-y-1.5">
                        {filteredSymbols.map((sym) => {
                          const expanded = selectedSymbolId === sym.id;
                          return (
                            <li key={sym.id} className={cn("rounded border px-2.5 py-1.5", expanded ? "border-primary bg-primary/5" : "border-border")}>
                              <button
                                type="button"
                                onClick={() => setSelectedSymbolId(expanded ? null : sym.id)}
                                className="flex w-full items-center justify-between gap-2 text-left"
                              >
                                <span className="truncate font-mono font-medium">{sym.name}</span>
                                <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
                                  {sym.kind} :{sym.line}
                                </span>
                              </button>
                              <div className="mt-1 flex gap-3 text-[10px] text-muted-foreground">
                                <span><Num p="measured">{sym.callers.length}</Num> callers</span>
                                <span><Num p="measured">{sym.callees.length}</Num> calls</span>
                              </div>
                              {expanded ? (
                                <div className="mt-2 space-y-2 border-t border-border/60 pt-2 font-mono text-[10px]">
                                  {sym.callers.length > 0 ? (
                                    <div>
                                      <p className="text-danger">Called by:</p>
                                      <ul className="mt-0.5 space-y-0.5">
                                        {sym.callers.map((c, idx) => (
                                          <li key={idx}>
                                            <button type="button" onClick={() => selectFile(c.file)} className="hover:text-primary hover:underline">
                                              {c.confidence === "low" ? "? " : ""}{c.file}:{c.line ?? "?"} ({c.symbol})
                                            </button>
                                          </li>
                                        ))}
                                      </ul>
                                    </div>
                                  ) : null}
                                  {sym.callees.length > 0 ? (
                                    <div>
                                      <p className="text-primary">Calls:</p>
                                      <ul className="mt-0.5 space-y-0.5">
                                        {sym.callees.map((c, idx) => (
                                          <li key={idx}>
                                            <button type="button" onClick={() => selectFile(c.file)} className="hover:text-primary hover:underline">
                                              {c.confidence === "low" ? "? " : ""}{c.file}:{c.line ?? "?"} ({c.symbol})
                                            </button>
                                          </li>
                                        ))}
                                      </ul>
                                    </div>
                                  ) : null}
                                </div>
                              ) : null}
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-4">
                <div>
                  <p className="text-[10px] uppercase tracking-wide text-muted-foreground">Graphify summary</p>
                  <p className="mt-1">
                    <Num p="measured">{d.stats.files ?? d.nodes.length}</Num> files ·{" "}
                    <Num p="measured">{d.symbols_count ?? 0}</Num> symbols ·{" "}
                    <Num p="measured">{d.stats.internal_edges ?? d.edges.length}</Num> imports
                  </p>
                </div>

                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const p = quickPath.trim();
                    if (p) {
                      selectFile(p);
                      setQuickPath("");
                    }
                  }}
                  className="flex gap-1.5"
                >
                  <input
                    value={quickPath}
                    onChange={(e) => setQuickPath(e.target.value)}
                    placeholder="Load file by path…"
                    aria-label="Load file by path"
                    className="h-7 min-w-0 flex-1 rounded border border-border bg-background px-2 font-mono text-[11px] outline-none focus:ring-1 focus:ring-ring"
                  />
                  <Button type="submit" size="sm" variant="outline" disabled={!quickPath.trim()}>
                    Open
                  </Button>
                </form>

                <div>
                  <p className="text-[10px] uppercase tracking-wide text-muted-foreground">Most depended hubs</p>
                  <ol className="mt-1.5 space-y-1 font-mono text-[11px]">
                    {hotNodes.map((n) => (
                      <li key={n.id} className="flex items-center gap-2">
                        <button type="button" className="truncate text-left hover:text-primary hover:underline" title={n.id} onClick={() => selectFile(n.id)}>
                          {n.id}
                        </button>
                        <Num p="measured" className="ml-auto shrink-0 text-muted-foreground">{n.in_degree}</Num>
                      </li>
                    ))}
                  </ol>
                </div>

                <div className="rounded-md border border-border bg-muted/30 p-2.5 text-[11px] text-muted-foreground space-y-1.5">
                  <p className="flex items-center gap-1.5 font-medium text-foreground">
                    <Eye size={12} className="text-primary" aria-hidden />
                    Click any node or use Search (<code>/</code>)
                  </p>
                  <p>
                    Inspect blast radius, symbol callers, HTTP/topic wires, and live byte savings vs. reading raw files.
                  </p>
                  <button
                    type="button"
                    onClick={() => patchParams({ view: "overview" })}
                    className="inline-flex items-center gap-1 text-primary hover:underline"
                  >
                    <Layers size={11} aria-hidden /> See What &amp; How it&apos;s indexed →
                  </button>
                </div>
              </div>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
