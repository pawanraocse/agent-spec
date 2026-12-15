export type GraphNode = {
  id: string;
  type?: string;
  lang?: string | null;
  layer?: string | null;
  service?: string | null;
  in_degree: number;
  out_degree?: number;
  endpoints_count?: number;
  symbols_count?: number;
  x?: number;
  y?: number;
  z?: number;
  fz?: number;
};

export type GraphEdge = {
  source: string | GraphNode;
  target: string | GraphNode;
  type?: string;
  detail?: string;
  confidence?: string;
};

export type PipelineStage = {
  id: string;
  title: string;
  detail: string;
  metric_label: string;
  metric_value: number | string;
};

export type PipelineMeta = {
  state: string;
  built: boolean;
  finished?: string | null;
  age_s?: number | null;
  duration_ms?: number | null;
  reparsed?: number | null;
  cached_hits?: number | null;
  cache_entries?: number | null;
  cache_bytes: number;
  graph_bytes: number;
  head?: { sha: string | null; branch: string | null };
  graph_git?: { branch: string | null; head_sha: string | null; dirty?: boolean | null } | null;
  error?: string | null;
  last_failure?: { finished: string; error: string | null } | null;
  parser_breakdown: { ast_files: number; regex_files: number; other_files: number };
  internal_resolution_pct: number;
  security_note: string;
  stages: PipelineStage[];
};

export type GraphRoi = {
  estimate: boolean;
  graph_queries: number;
  whole_file_reads: number;
  whole_file_bytes: number;
  saved_tokens: number;
  saved_usd: number;
};

export type LayerViolation = {
  source: string;
  target: string;
  source_layer?: string;
  target_layer?: string;
  type?: string;
};

export type GraphOverview = {
  built?: boolean;
  state?: string;
  error?: string | null;
  version?: string;
  generated?: string;
  stack?: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  integration_edges?: GraphEdge[];
  ambiguous_edges?: GraphEdge[];
  /** Script-to-script edges: one script runs another by path (H-068). */
  invoke_edges?: GraphEdge[];
  stats: Record<string, unknown> & {
    files?: number;
    internal_edges?: number;
    integration_edges?: number;
    external_packages?: number;
    test_files?: number;
    cycles?: number;
    services?: number;
    endpoints?: number;
    topics?: number;
    layer_violations?: number;
    languages?: Record<string, number>;
    layers?: Record<string, number>;
    most_depended?: [string, number][];
    top_external?: [string, number][];
  };
  services?: Record<string, string>;
  layer_violations?: LayerViolation[];
  conventions?: Record<string, string>;
  topics?: Record<string, { producers?: string[]; consumers?: string[] }>;
  external?: [string, number][];
  cycles?: string[][];
  orphans?: string[];
  orphan_count?: number;
  symbols_count?: number;
  calls_count?: number;
  unresolved_count?: number;
  endpoints?: { route: string; file: string; service?: string | null }[];
  pipeline?: PipelineMeta;
  roi?: GraphRoi | null;
};

export type GraphSearchHit = {
  kind: "file" | "symbol" | "endpoint" | "topic";
  id: string;
  label: string;
  sublabel: string;
  file: string;
  files?: string[];
  line?: number;
  sym_kind?: string;
  lang?: string | null;
  layer?: string | null;
  service?: string | null;
  in_degree?: number;
  reason?: "match" | "neighbour";
  bytes?: number;
  score: number;
};

export type GraphContextEdge = {
  source: string;
  target: string;
  type: "imports" | "calls" | string;
  symbol?: string;
  line?: number | null;
  confidence?: "extracted" | "name-resolved" | string;
};

export type GraphSearchResult = {
  query: string;
  kind?: string;
  mode: "find" | "context";
  hits: GraphSearchHit[];
  counts_by_kind?: Record<string, number>;
  truncated?: boolean;
  terms?: string[];
  context_files?: GraphSearchHit[];
  edges?: GraphContextEdge[];
  pack_text?: string;
  cli_command?: string;
  console_prompt?: string;
  token_proof?: {
    raw_bytes: number;
    graphify_bytes: number;
    raw_tokens_est: number;
    graphify_tokens_est: number;
    reduction_pct: number;
    files_compared: number;
  } | null;
};

export type SymbolRef = {
  symbol: string;
  file: string;
  line?: number | null;
  confidence?: string;
};

export type FileSymbol = {
  id: string;
  name: string;
  kind: string;
  line: number;
  callees: SymbolRef[];
  callers: SymbolRef[];
};

export type GraphNodeDetail = {
  node: GraphNode & {
    endpoints: string[];
    routes: string[];
    http_calls: string[];
    produces: string[];
    consumes: string[];
    bytes: number;
  };
  imports: string[];
  direct_dependents: string[];
  blast_files: string[];
  transitive_count: number;
  integration: { type: string; direction: "outgoing" | "incoming"; other: string; detail: string }[];
  ambiguous: { direction: "outgoing" | "incoming"; other: string; detail: string }[];
  symbols: FileSymbol[];
  cli_command: string;
  token_proof: {
    target_bytes: number;
    blast_raw_bytes: number;
    files_in_scope: number;
    graphify_bytes: number;
    naive_tokens_est: number;
    graphify_tokens_est: number;
    reduction_pct: number;
  };
};

export type GraphLens = "topology" | "layers" | "wires" | "health";

export const DEFAULT_NODE_CAP = 600;

export const LAYER_PALETTE: Record<string, string> = {
  controller: "#38bdf8",
  service: "#a78bfa",
  repository: "#34d399",
  util: "#2dd4bf",
  config: "#fbbf24",
  test: "#64748b",
  other: "#60a5fa",
};

const LAYER_ORDER = ["controller", "service", "repository", "util", "config", "other", "test"];

export function layerKey(layer?: string | null): string {
  return !layer || layer === "unknown" ? "other" : layer.toLowerCase();
}

export function layerColor(layer?: string | null): string {
  const k = layerKey(layer);
  return LAYER_PALETTE[k] ?? "#94a3b8";
}

export function layerZ(layer?: string | null): number {
  const idx = LAYER_ORDER.indexOf(layerKey(layer));
  const rank = idx === -1 ? 4 : idx;
  return (3 - rank) * 55;
}

/** Vertical Y-band coordinate for 2D Layer Stack (controller top -> test bottom). */
export function layerY2D(layer?: string | null): number {
  const idx = LAYER_ORDER.indexOf(layerKey(layer));
  const rank = idx === -1 ? 4 : idx;
  return (rank - 3) * 70;
}

export function edgeEndpointId(ep: string | GraphNode): string {
  return typeof ep === "object" ? ep.id : ep;
}

export type ThemePalette = {
  bg: string;
  fg: string;
  primary: string;
  danger: string;
  warning: string;
  accent: string;
  /** `invokes` edges: a script run by path. */
  invoke: string;
  mutedLink: string;
};

export function readThemePalette(): ThemePalette {
  const isLight = typeof document !== "undefined" && document.documentElement.classList.contains("light");
  if (isLight) {
    return {
      bg: "#ffffff",
      fg: "#0f172a",
      primary: "#0284c7",
      danger: "#dc2626",
      warning: "#d97706",
      accent: "#7c3aed",
      invoke: "#059669",
      mutedLink: "rgba(100, 116, 139, 0.22)",
    };
  }
  return {
    bg: "#0b101b",
    fg: "#f8fafc",
    primary: "#38bdf8",
    danger: "#f87171",
    warning: "#fbbf24",
    accent: "#a78bfa",
    invoke: "#34d399",
    mutedLink: "rgba(148, 163, 184, 0.22)",
  };
}

export type ViewportFilter = {
  lens: GraphLens;
  layerFilter: string;
  langFilter: string;
  showAllUnlinked: boolean;
  showWires: boolean;
  showAmbiguous: boolean;
  /** Draw `invokes` edges; omitted means shown. */
  showInvokes?: boolean;
  capNodes: boolean;
  focusId: string | null;
  highlightFiles: Set<string>;
};

export function selectViewportGraph(
  overview: GraphOverview | undefined,
  opts: ViewportFilter,
): { nodes: GraphNode[]; links: GraphEdge[]; capped: boolean; totalMatched: number } {
  if (!overview) return { nodes: [], links: [], capped: false, totalMatched: 0 };

  const rawEdges = [...(overview.edges ?? []), ...(overview.integration_edges ?? []), ...(overview.ambiguous_edges ?? []), ...(overview.invoke_edges ?? [])];
  const allRawEdges = rawEdges.filter((e) => {
    const et = e.type ?? "imports";
    if ((et === "http" || et === "message") && !opts.showWires && opts.lens !== "wires") return false;
    if (et === "imports_ambiguous" && !opts.showAmbiguous) return false;
    if (et === "invokes" && opts.showInvokes === false) return false;
    return true;
  });

  const linked = new Set<string>();
  const wireNodes = new Set<string>();
  const violationNodes = new Set<string>();
  const cycleNodes = new Set<string>();

  for (const e of allRawEdges) {
    const s = edgeEndpointId(e.source);
    const t = edgeEndpointId(e.target);
    linked.add(s);
    linked.add(t);
    if (e.type === "http" || e.type === "message") {
      wireNodes.add(s);
      wireNodes.add(t);
    }
  }
  for (const v of overview.layer_violations ?? []) {
    violationNodes.add(v.source);
    violationNodes.add(v.target);
  }
  for (const cyc of overview.cycles ?? []) {
    for (const c of cyc) cycleNodes.add(c);
  }

  const eligible = (overview.nodes ?? []).filter((n) => {
    if (opts.layerFilter && layerKey(n.layer) !== opts.layerFilter) return false;
    if (opts.langFilter && (n.lang ?? "") !== opts.langFilter) return false;
    if (opts.lens === "wires" && !wireNodes.has(n.id) && n.id !== opts.focusId && !opts.highlightFiles.has(n.id)) {
      return false;
    }
    if (opts.lens === "health") {
      const hot = n.in_degree >= 5 || cycleNodes.has(n.id) || violationNodes.has(n.id) || n.id === opts.focusId || opts.highlightFiles.has(n.id);
      if (!hot) return false;
    }
    if (!opts.showAllUnlinked && !linked.has(n.id) && n.id !== opts.focusId && !opts.highlightFiles.has(n.id)) {
      return false;
    }
    return true;
  });

  // Always inject focused/highlighted files + 1-hop neighbors even under the 600-node budget.
  const pinned = new Set<string>(opts.highlightFiles);
  if (opts.focusId) pinned.add(opts.focusId);
  if (pinned.size > 0) {
    for (const e of allRawEdges) {
      const s = edgeEndpointId(e.source);
      const t = edgeEndpointId(e.target);
      if (pinned.has(s)) pinned.add(t);
      if (pinned.has(t)) pinned.add(s);
    }
  }

  const totalMatched = eligible.length;
  let chosen = eligible;
  let capped = false;
  if (opts.capNodes && eligible.length > DEFAULT_NODE_CAP) {
    capped = true;
    const prioritized = [...eligible].sort((a, b) => {
      const ap = pinned.has(a.id) ? 1 : 0;
      const bp = pinned.has(b.id) ? 1 : 0;
      if (ap !== bp) return bp - ap;
      const aw = wireNodes.has(a.id) || violationNodes.has(a.id) || cycleNodes.has(a.id) ? 1 : 0;
      const bw = wireNodes.has(b.id) || violationNodes.has(b.id) || cycleNodes.has(b.id) ? 1 : 0;
      if (aw !== bw) return bw - aw;
      return b.in_degree - a.in_degree;
    });
    chosen = prioritized.slice(0, DEFAULT_NODE_CAP);
  }

  // Dynamically merge any pinned nodes outside current filter so instant search never misses.
  const chosenSet = new Set(chosen.map((n) => n.id));
  const extraPinned = (overview.nodes ?? []).filter((n) => pinned.has(n.id) && !chosenSet.has(n.id));
  const finalNodes = [...chosen, ...extraPinned].map((n) => ({
    ...n,
    ...(opts.lens === "layers" ? { fz: layerZ(n.layer) } : {}),
  }));
  const nodeIds = new Set(finalNodes.map((n) => n.id));

  const seenEdges = new Set<string>();
  const finalLinks: GraphEdge[] = [];
  for (const e of allRawEdges) {
    const s = edgeEndpointId(e.source);
    const t = edgeEndpointId(e.target);
    if (!nodeIds.has(s) || !nodeIds.has(t)) continue;
    if (opts.lens === "wires" && e.type !== "http" && e.type !== "message" && !opts.highlightFiles.has(s) && s !== opts.focusId) {
      continue;
    }
    const key = `${s}\0${t}\0${e.type ?? "imports"}`;
    if (seenEdges.has(key)) continue;
    seenEdges.add(key);
    finalLinks.push({ source: s, target: t, type: e.type ?? "imports", detail: e.detail, confidence: e.confidence });
  }

  return { nodes: finalNodes, links: finalLinks, capped, totalMatched };
}
