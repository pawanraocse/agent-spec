import { lazy, Suspense, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { apiGet } from "../api/client";
import { Num, Prov } from "../components/Num";
import { Card, CardHeader, Empty } from "../components/ui/card";
import { useTrailLink } from "../components/Breadcrumbs";
import { readThemePalette } from "./graphTypes";
import type { SceneLink, SceneNode } from "./Scene3D";

const Scene3D = lazy(() => import("./Scene3D"));

export type GalaxyNode = { id: string; kind: "chat" | "request" | "file" | "kept"; label: string; how?: string; tokens?: number;
  kept_out?: number; trace_id?: string; span_id?: string; provenance?: "measured" | "estimated"; sized?: boolean };
export type Galaxy = { session_id: string; nodes: GalaxyNode[]; links: { source: string; target: string }[];
  totals: { files: number; entered: number; kept_out: number; unsized?: number; truncated: boolean }; provenance: "measured" | "estimated" };

export const HOW: Record<string, { label: string; color: (p: ReturnType<typeof readThemePalette>) => string }> = {
  graph: { label: "graph answer", color: (p) => p.primary },
  ranged: { label: "ranged read", color: () => "#10b981" },
  whole: { label: "whole file", color: (p) => p.danger },
  subagent: { label: "read in a subagent", color: (p) => p.accent },
  read: { label: "read (range not recorded)", color: (p) => p.warning },
};

/** Galaxy payload -> scene: files sized by tokens, kept-out twins faded, requests as hubs. */
export function galaxyScene(g: Galaxy): { nodes: SceneNode[]; links: SceneLink[] } {
  const pal = readThemePalette();
  const nodes = g.nodes.map((n) => {
    const tint = HOW[n.how ?? "read"]?.color(pal) ?? pal.mutedLink;
    if (n.kind === "chat") return { id: n.id, label: n.label, val: 10, color: pal.fg };
    if (n.kind === "request") return { id: n.id, label: n.label, val: 4, color: pal.mutedLink };
    const size = 1 + Math.sqrt(Math.max(0, n.tokens ?? 0)) / 6;
    const label = n.kind === "kept"
      ? `${n.label}: ${(n.tokens ?? 0).toLocaleString()} tokens kept out (estimated)`
      : n.sized === false
        ? `${n.label}: via ${HOW[n.how ?? "read"]?.label ?? n.how}, size not recorded`
        : `${n.label}: ${(n.tokens ?? 0).toLocaleString()} tokens via ${HOW[n.how ?? "read"]?.label ?? n.how} (${n.provenance})`;
    return { id: n.id, label, val: size, color: n.kind === "kept" ? fade(tint) : tint };
  });
  return { nodes, links: g.links.map((l) => ({ ...l, width: 0.6 })) };
}

function fade(hex: string): string {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m) return "rgba(148,163,184,0.25)";
  const v = parseInt(m[1], 16);
  return `rgba(${(v >> 16) & 255},${(v >> 8) & 255},${v & 255},0.22)`;
}

/** H-080: the chat detail's 3D tab: one node per file that entered a context. */
export function ContextGalaxy({ sessionId }: { sessionId: string }) {
  const nav = useNavigate();
  const link = useTrailLink("Context galaxy");
  const [unsupported, setUnsupported] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["galaxy", sessionId], queryFn: () => apiGet<Galaxy>(`/api/sessions/${encodeURIComponent(sessionId)}/galaxy`) });
  const scene = useMemo(() => (q.data ? galaxyScene(q.data) : null), [q.data]);
  const byId = useMemo(() => new Map((q.data?.nodes ?? []).map((n) => [n.id, n])), [q.data]);
  if (q.isLoading) return <p className="p-4 text-xs text-muted-foreground">Loading the galaxy…</p>;
  if (!q.data || !q.data.totals.files) return <Empty title="Nothing to draw" hint="No file reads or graph answers were recorded by the hooks in this chat." />;
  const t = q.data.totals;
  const open = (id: string) => {
    const n = byId.get(id);
    if (n?.trace_id) nav(link(`/requests/${encodeURIComponent(n.trace_id)}${n.span_id ? `?span=${encodeURIComponent(n.span_id)}` : ""}`));
  };
  const files = q.data.nodes.filter((n) => n.kind === "file");
  return (
    <Card>
      <CardHeader title={<span className="flex items-center gap-2">Context galaxy <Prov p={q.data.provenance} /></span>}
        subtitle={<><Num p="measured">{t.files}</Num> files entered the chat's contexts, <Num p={q.data.provenance}>{t.entered.toLocaleString()}</Num> tokens; faded: <Num p="estimated">{t.kept_out.toLocaleString()}</Num> tokens the ledger counts as kept out{t.unsized ? <>; <Num p="measured">{t.unsized}</Num> with no recorded size</> : null}</>} />
      <div className="flex flex-wrap gap-3 px-4 pb-2 text-[11px]" aria-label="Legend">
        {Object.entries(HOW).map(([k, v]) => (
          <span key={k} className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full" style={{ background: v.color(readThemePalette()) }} />{v.label}</span>
        ))}
      </div>
      <div className="px-4 pb-4">
        {unsupported ? <p className="text-xs text-muted-foreground">{unsupported}</p> : (
          <Suspense fallback={<p className="text-xs text-muted-foreground">Starting WebGL…</p>}>
            {scene ? <Scene3D name="Context galaxy" label="3D context galaxy of this chat" nodes={scene.nodes} links={scene.links} height={420} onSelect={open} onUnsupported={setUnsupported} /> : null}
          </Suspense>
        )}
        <details className="mt-2 text-xs">
          <summary className="cursor-pointer text-muted-foreground">The same files as a list</summary>
          <ul className="mt-1 space-y-0.5">
            {files.map((f) => (
              <li key={f.id} className="flex gap-2">
                <button type="button" className="truncate text-left hover:underline" onClick={() => open(f.id)}>{f.label}</button>
                <span className="ml-auto shrink-0 text-muted-foreground">{HOW[f.how ?? "read"]?.label} · {f.sized === false ? "size not recorded" : <><Num p={f.provenance ?? "estimated"}>{(f.tokens ?? 0).toLocaleString()}</Num> tok</>}{f.kept_out ? <> · <Num p="estimated">{f.kept_out.toLocaleString()}</Num> kept out</> : null}</span>
              </li>
            ))}
          </ul>
        </details>
      </div>
    </Card>
  );
}
