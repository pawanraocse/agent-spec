import { lazy, Suspense, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../api/client";
import { Num, Prov } from "../components/Num";
import { Card, CardHeader, Empty } from "../components/ui/card";
import { readThemePalette } from "./graphTypes";
import type { SceneLink, SceneNode } from "./Scene3D";

const Scene3D = lazy(() => import("./Scene3D"));

export type MeshGraph = { built: boolean; repos: string[]; nodes: { id: string; repo: string; path: string }[];
  edges: { source: string; target: string; type: string; cross_repo: boolean }[]; truncated: boolean };
type BlastRadius = { file: string; incoming: { source: string }[]; blast_radius: { file: string }[] };

const REPO_COLORS = ["#60a5fa", "#f472b6", "#34d399", "#fbbf24", "#a78bfa", "#fb7185", "#22d3ee", "#a3e635"];

/** Mesh graph -> scene: a hub per repo holds its files together; cross-repo edges arc, coloured
 *  by type; edges inside the selected file's blast radius carry particles. */
export function constellationScene(g: MeshGraph, blast: Set<string>): { nodes: SceneNode[]; links: SceneLink[] } {
  const pal = readThemePalette();
  const color = (repo: string) => REPO_COLORS[Math.max(0, g.repos.indexOf(repo)) % REPO_COLORS.length];
  const byType: Record<string, string> = { imports: pal.primary, http: pal.accent, message: pal.warning, invokes: pal.invoke };
  const nodes: SceneNode[] = [
    ...g.repos.map((r) => ({ id: `repo:${r}`, label: `repo ${r}`, val: 9, color: color(r), group: r })),
    ...g.nodes.map((n) => ({ id: n.id, label: n.id, val: blast.has(n.id) ? 4 : 1.4, color: blast.has(n.id) ? pal.danger : color(n.repo), group: n.repo })),
  ];
  const links: SceneLink[] = [
    ...g.nodes.map((n) => ({ source: n.id, target: `repo:${n.repo}`, color: "rgba(148,163,184,0.12)", width: 0.2 })),
    ...g.edges.map((e) => {
      const hot = blast.has(e.source) && blast.has(e.target);
      return { source: e.source, target: e.target, curvature: e.cross_repo ? 0.35 : 0,
        color: hot ? pal.danger : e.cross_repo ? byType[e.type] ?? pal.accent : "rgba(148,163,184,0.3)",
        width: e.cross_repo || hot ? 1.4 : 0.3, particles: hot ? 3 : 0 };
    }),
  ];
  return { nodes, links };
}

/** H-081: Project › Repos in 3D. */
export function RepoConstellation() {
  const [file, setFile] = useState<string | null>(null);
  const [unsupported, setUnsupported] = useState<string | null>(null);
  const g = useQuery({ queryKey: ["mesh-graph"], queryFn: () => apiGet<MeshGraph>("/api/mesh/graph") });
  const q = useQuery({ queryKey: ["mesh-query", file], enabled: !!file,
    queryFn: () => apiGet<BlastRadius>(`/api/mesh/query?file=${encodeURIComponent(file ?? "")}`) });
  const blast = useMemo(() => new Set(file && q.data ? [file, ...q.data.blast_radius.map((b) => b.file), ...q.data.incoming.map((i) => i.source)] : []), [file, q.data]);
  const scene = useMemo(() => (g.data ? constellationScene(g.data, blast) : null), [g.data, blast]);
  if (!g.data?.built || !g.data.nodes.length) return <Empty title="No mesh graph yet" hint={<code>graphify-mesh.py build</code>} />;
  const cross = g.data.edges.filter((e) => e.cross_repo).length;
  return (
    <Card>
      <CardHeader title={<span className="flex items-center gap-2">Repo constellation <Prov p="measured" /></span>}
        subtitle={<><Num p="measured">{g.data.repos.length}</Num> repos · <Num p="measured">{g.data.nodes.length}</Num> files · <Num p="measured">{cross}</Num> cross-repo edges. Click a file to play its cross-repo blast radius.</>} />
      <div className="px-4 pb-4">
        {unsupported ? <p className="text-xs text-muted-foreground">{unsupported}</p> : (
          <Suspense fallback={<p className="text-xs text-muted-foreground">Starting WebGL…</p>}>
            {scene ? <Scene3D name="Repo constellation" label="3D constellation of the mesh repositories" nodes={scene.nodes} links={scene.links} height={440}
              onSelect={(id) => { if (!id.startsWith("repo:")) setFile(id); }} onUnsupported={setUnsupported} /> : null}
          </Suspense>
        )}
        {file ? (
          <p className="mt-2 text-xs" aria-live="polite" data-testid="constellation-blast">
            <code>{file}</code>: {q.isLoading ? "querying…" : <><Num p="measured">{Math.max(0, blast.size - 1)}</Num> files in its cross-repo blast radius</>}
          </p>
        ) : null}
      </div>
    </Card>
  );
}
