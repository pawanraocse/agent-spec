import { useState } from "react";
import { AlertTriangle, CheckCircle2, Cpu, Database, GitBranch, HardDrive, Layers, Network, RefreshCw, ShieldCheck, Workflow } from "lucide-react";
import { Num, Stat } from "../components/Num";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Card, CardHeader, Empty } from "../components/ui/card";
import { cn, fmtBytes, fmtTokens, pl, relTime } from "../lib/utils";
import { layerColor, type GraphOverview } from "./graphTypes";
import { OperatorCommandsCard } from "./OperatorCommandsCard";
import { RepoFreshness, type MeshRepo } from "./RepoFreshness";

type DetailTab = "hubs" | "wires" | "endpoints" | "checks" | "external";

type Props = {
  data: GraphOverview;
  rebuilding: boolean;
  onRebuild: () => void;
  onInspectFile: (fileId: string, lens?: "topology" | "layers" | "wires" | "health") => void;
  repos?: MeshRepo[];
  searchChunks?: number | null;
};

const shortSha = (sha?: string | null) => (sha ? sha.slice(0, 7) : "—");

/** "What & How It's Indexed" transparency view with live pipeline metrics, distributions, and clickable drill-downs. */
export function GraphIndexOverview({ data, rebuilding, onRebuild, onInspectFile, repos, searchChunks }: Props) {
  const [tab, setTab] = useState<DetailTab>("hubs");
  const stats = data.stats ?? {};
  const pipe = data.pipeline;
  const languages = Object.entries(stats.languages ?? {}).sort((a, b) => b[1] - a[1]);
  const layers = Object.entries(stats.layers ?? {}).sort((a, b) => b[1] - a[1]);
  const totalFiles = stats.files ?? data.nodes.length;
  const maxLang = Math.max(1, languages[0]?.[1] ?? 1);
  const maxLayer = Math.max(1, layers[0]?.[1] ?? 1);

  const violations = data.layer_violations ?? [];
  const cycles = data.cycles ?? [];
  const wires = data.integration_edges ?? [];
  const topics = Object.entries(data.topics ?? {});
  const endpoints = data.endpoints ?? [];
  const external = data.external ?? stats.top_external ?? [];
  const hubs = (stats.most_depended ?? []).length
    ? stats.most_depended!
    : ([...data.nodes].sort((a, b) => b.in_degree - a.in_degree).slice(0, 12).map((n) => [n.id, n.in_degree]) as [string, number][]);

  const TABS: { id: DetailTab; label: string; count?: number }[] = [
    { id: "hubs", label: "Most depended hubs", count: hubs.length },
    { id: "wires", label: "Services & wires", count: wires.length + topics.length },
    { id: "endpoints", label: "Endpoints", count: endpoints.length },
    { id: "checks", label: "Cycles & layer checks", count: cycles.length + violations.length },
    { id: "external", label: "External & orphans", count: external.length + (data.orphan_count ?? 0) },
  ];

  return (
    <div className="scrollbar-thin h-full overflow-auto space-y-5 p-6">
      {repos && repos.length > 1 ? <RepoFreshness repos={repos} /> : null}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        <Stat
          label="Files indexed"
          value={totalFiles}
          p="measured"
          hint={<><Num p="measured">{stats.test_files ?? 0}</Num> tests · <Num p="measured">{data.orphan_count ?? 0}</Num> unlinked</>}
        />
        <Stat
          label="Symbols & calls"
          value={data.symbols_count ?? 0}
          p="measured"
          hint={<><Num p="measured">{data.calls_count ?? 0}</Num> resolved call edges</>}
        />
        <Stat
          label="Import edges"
          value={stats.internal_edges ?? 0}
          p="measured"
          hint={<><Num p="measured">{pipe?.internal_resolution_pct ?? 0}</Num>% internal resolution</>}
        />
        <Stat
          label="Wires & endpoints"
          value={(stats.endpoints ?? 0) + wires.length}
          p="measured"
          hint={<><Num p="measured">{topics.length}</Num> {pl(topics.length, "topic")} · <Num p="measured">{Object.keys(data.services ?? {}).length}</Num> {pl(Object.keys(data.services ?? {}).length, "service")}</>}
        />
        <Stat
          label="Architecture checks"
          value={cycles.length + violations.length}
          p="measured"
          hint={<><Num p="measured">{cycles.length}</Num> cycles · <Num p="measured">{violations.length}</Num> layer violations</>}
        />
        {data.roi ? (
          <Stat
            label="Kept out by graph queries"
            value={fmtTokens(data.roi.saved_tokens)}
            p="estimated"
            hint={<><Num p="measured">{data.roi.graph_queries}</Num> graph queries instead of file reads (same figure as Today)</>}
          />
        ) : (
          <Stat
            label="External packages"
            value={stats.external_packages ?? external.length}
            p="measured"
            hint={<><Num p="measured">{data.unresolved_count ?? 0}</Num> cross-repo candidates</>}
          />
        )}
      </div>

      {/* How Graphify indexes the repo: 5-stage deterministic pipeline */}
      <Card>
        <CardHeader
          title={<span className="flex items-center gap-2"><Workflow size={15} className="text-primary" aria-hidden />How Graphify indexes this project</span>}
          subtitle={
            pipe
              ? <>Stack: <span className="font-medium text-foreground">{data.stack || "Auto-detected"}</span> · <Num p="measured">{pipe.parser_breakdown.ast_files}</Num> AST files + <Num p="measured">{pipe.parser_breakdown.regex_files}</Num> regex-extracted files</>
              : "5-stage deterministic indexer writing knowledge-graph.json"
          }
          right={
            <div className="flex items-center gap-2">
              {pipe ? (
                <Badge tone={pipe.state === "current" ? "success" : pipe.state === "failed" ? "danger" : "warning"}>
                  {pipe.state}
                </Badge>
              ) : null}
              <Button variant="outline" size="sm" disabled={rebuilding} onClick={onRebuild}>
                <RefreshCw size={12} className={rebuilding ? "animate-spin" : ""} aria-hidden />
                {rebuilding ? "Rebuilding…" : "Rebuild graph"}
              </Button>
            </div>
          }
        />

        <div className="grid gap-3 p-4 md:grid-cols-5">
          {(pipe?.stages ?? []).map((st, idx) => (
            <div key={st.id} className="relative flex flex-col justify-between rounded-md border border-border bg-muted/25 p-3">
              <div>
                <div className="flex items-center justify-between gap-2 text-[10px] font-semibold uppercase tracking-wide text-primary">
                  <span data-figure-exempt>Stage {idx + 1}</span>
                </div>
                <p className="mt-1 text-xs font-semibold text-foreground">{st.title}</p>
                <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground" data-figure-exempt>{st.detail}</p>
              </div>
              <div className="mt-3 border-t border-border/60 pt-2">
                <p className="text-[10px] uppercase tracking-wide text-muted-foreground">{st.metric_label}</p>
                <p className="text-base font-semibold text-foreground">
                  <Num p="measured">{st.metric_value}</Num>
                </p>
              </div>
            </div>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-border bg-muted/20 px-4 py-2.5 text-[11px] text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <ShieldCheck size={13} className="text-success" aria-hidden />
            {pipe?.security_note ?? "Structural metadata only — no raw source blobs stored."}
          </span>
          {pipe?.head?.sha ? (
            <span className="inline-flex items-center gap-1 font-mono">
              <GitBranch size={12} aria-hidden />
              <span>Built <span className="text-foreground">{shortSha(pipe.graph_git?.head_sha)}</span> · HEAD <span className="text-foreground">{shortSha(pipe.head.sha)}</span></span>
            </span>
          ) : null}
          {pipe ? (
            <span className="ml-auto inline-flex items-center gap-1.5">
              <HardDrive size={12} aria-hidden />
              <span>Graph <Num p="measured">{fmtBytes(pipe.graph_bytes)}</Num> · Cache <Num p="measured">{fmtBytes(pipe.cache_bytes)}</Num>{pipe.finished ? <> · built <time dateTime={pipe.finished}>{relTime(pipe.finished)}</time></> : null}</span>
            </span>
          ) : null}
        </div>
      </Card>

      {/* Operator CLI & Disk Artifacts */}
      <OperatorCommandsCard pipeline={pipe} searchChunks={searchChunks} />

      {/* What is indexed: Languages + Layers */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title={<span className="flex items-center gap-2"><Cpu size={14} className="text-primary" aria-hidden />Languages & extractors</span>} subtitle="Python uses full ast.parse; Java, Kotlin, TS & JS use symbol/import regex parsers." />
          <div className="space-y-2.5 p-4 text-xs">
            {languages.length === 0 ? <Empty title="No language breakdown" /> : languages.map(([lang, count]) => {
              const mode = lang === "python" ? "AST" : ["java", "kotlin", "typescript", "javascript"].includes(lang) ? "Regex" : "Imports";
              return (
                <div key={lang} className="space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2 font-mono font-medium">
                      {lang}
                      <Badge tone={mode === "AST" ? "success" : mode === "Regex" ? "primary" : "neutral"}>{mode}</Badge>
                    </span>
                    <span className="text-muted-foreground">
                      <Num p="measured">{count}</Num> files
                    </span>
                  </div>
                  <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                    <div className="h-full rounded-full bg-primary" style={{ width: `${Math.max(4, Math.round((count / maxLang) * 100))}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </Card>

        <Card>
          <CardHeader title={<span className="flex items-center gap-2"><Layers size={14} className="text-accent" aria-hidden />Architectural layers</span>} subtitle={<span data-figure-exempt>Classified by path segments and filename conventions for violation checks and 3D Z-planes.</span>} />
          <div className="space-y-2.5 p-4 text-xs">
            {layers.length === 0 ? <Empty title="No layers classified" /> : layers.map(([layer, count]) => (
              <div key={layer} className="space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-2 font-mono font-medium">
                    <span className="h-2.5 w-2.5 rounded-full" style={{ background: layerColor(layer) }} aria-hidden />
                    {layer}
                  </span>
                  <span className="text-muted-foreground">
                    <Num p="measured">{count}</Num> files
                  </span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                  <div className="h-full rounded-full" style={{ width: `${Math.max(4, Math.round((count / maxLayer) * 100))}%`, background: layerColor(layer) }} />
                </div>
              </div>
            ))}
          </div>
        </Card>
      </div>

      {/* Clickable Inventory & Architecture Audit */}
      <Card>
        <div className="flex flex-wrap items-center gap-1 border-b border-border px-4 py-2">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={cn(
                "rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                tab === t.id ? "bg-primary/15 text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              {t.label}
              {typeof t.count === "number" ? (
                <span className="ml-1.5 rounded bg-muted px-1 py-0.5 text-[10px] text-foreground">
                  <Num p="measured">{t.count}</Num>
                </span>
              ) : null}
            </button>
          ))}
        </div>

        <div className="p-4 text-xs">
          {tab === "hubs" ? (
            hubs.length === 0 ? <Empty title="No internal dependency hubs yet" /> : (
              <table className="w-full">
                <thead className="text-left text-muted-foreground">
                  <tr><th className="py-1.5 font-medium">File</th><th className="py-1.5 text-right font-medium">Direct dependents</th><th className="py-1.5 text-right font-medium">Action</th></tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {hubs.map(([fid, deg]) => (
                    <tr key={fid}>
                      <td className="py-1.5 font-mono">{fid}</td>
                      <td className="py-1.5 text-right"><Num p="measured">{deg}</Num></td>
                      <td className="py-1.5 text-right">
                        <button type="button" onClick={() => onInspectFile(fid)} className="text-primary hover:underline">
                          Explore in graph →
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          ) : tab === "wires" ? (
            <div className="space-y-4">
              {Object.keys(data.services ?? {}).length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  {Object.entries(data.services ?? {}).map(([root, svc]) => (
                    <Badge key={root} tone="primary" className="normal-case font-mono">
                      <Network size={11} aria-hidden /> {svc} ({root || "."}/)
                    </Badge>
                  ))}
                </div>
              ) : null}
              {wires.length === 0 && topics.length === 0 ? (
                <Empty title="No HTTP or message wires detected" hint="Integration edges appear when Graphify matches service HTTP clients or message topics." />
              ) : (
                <div className="space-y-2">
                  {wires.map((w, i) => {
                    const src = typeof w.source === "object" ? w.source.id : w.source;
                    const tgt = typeof w.target === "object" ? w.target.id : w.target;
                    return (
                      <div key={i} className="flex flex-wrap items-center justify-between gap-2 rounded border border-border px-3 py-1.5">
                        <div className="flex items-center gap-2 font-mono">
                          <Badge tone={w.type === "http" ? "primary" : "accent"}>{w.type}</Badge>
                          <button type="button" onClick={() => onInspectFile(src, "wires")} className="hover:text-primary hover:underline">{src}</button>
                          <span className="text-muted-foreground">→</span>
                          <button type="button" onClick={() => onInspectFile(tgt, "wires")} className="hover:text-primary hover:underline">{tgt}</button>
                        </div>
                        {w.detail ? <span className="font-mono text-[10px] text-muted-foreground">{w.detail}</span> : null}
                      </div>
                    );
                  })}
                  {topics.map(([topic, info]) => (
                    <div key={topic} className="flex flex-wrap items-center justify-between gap-2 rounded border border-border px-3 py-1.5">
                      <span className="font-mono font-medium"><Badge tone="warning">topic</Badge> {topic}</span>
                      <span className="text-muted-foreground">
                        <Num p="measured">{info.producers?.length ?? 0}</Num> producers · <Num p="measured">{info.consumers?.length ?? 0}</Num> consumers
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ) : tab === "endpoints" ? (
            endpoints.length === 0 ? <Empty title="No HTTP routes detected" /> : (
              <table className="w-full">
                <thead className="text-left text-muted-foreground">
                  <tr><th className="py-1.5 font-medium">Route</th><th className="py-1.5 font-medium">Handler file</th><th className="py-1.5 font-medium">Service</th></tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {endpoints.map((ep, i) => (
                    <tr key={`${ep.file}-${ep.route}-${i}`}>
                      <td className="py-1.5 font-mono text-primary">{ep.route}</td>
                      <td className="py-1.5 font-mono">
                        <button type="button" onClick={() => onInspectFile(ep.file)} className="hover:text-primary hover:underline">
                          {ep.file}
                        </button>
                      </td>
                      <td className="py-1.5 font-mono text-muted-foreground">{ep.service || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          ) : tab === "checks" ? (
            cycles.length === 0 && violations.length === 0 ? (
              <div className="flex items-center gap-2 rounded-md border border-success/30 bg-success/10 px-3 py-2 text-success">
                <CheckCircle2 size={14} aria-hidden />
                Zero circular import chains and zero architectural layer violations detected.
              </div>
            ) : (
              <div className="space-y-3">
                {violations.map((v, i) => (
                  <div key={`v-${i}`} className="flex flex-wrap items-center gap-2 rounded border border-danger/30 bg-danger/5 px-3 py-2">
                    <AlertTriangle size={13} className="text-danger" aria-hidden />
                    <span className="font-mono">{v.source_layer ?? "?"} → {v.target_layer ?? "?"}</span>
                    <button type="button" onClick={() => onInspectFile(v.source, "health")} className="font-mono text-primary hover:underline">{v.source}</button>
                    <span>imports</span>
                    <button type="button" onClick={() => onInspectFile(v.target, "health")} className="font-mono text-primary hover:underline">{v.target}</button>
                  </div>
                ))}
                {cycles.map((c, i) => (
                  <div key={`c-${i}`} className="flex flex-wrap items-center gap-1.5 rounded border border-warning/30 bg-warning/5 px-3 py-2 font-mono">
                    <Badge tone="warning">cycle</Badge>
                    {c.map((fid, idx) => (
                      <span key={`${fid}-${idx}`} className="inline-flex items-center gap-1">
                        {idx > 0 ? <span className="text-muted-foreground">→</span> : null}
                        <button type="button" onClick={() => onInspectFile(fid, "health")} className="hover:text-primary hover:underline">{fid}</button>
                      </span>
                    ))}
                  </div>
                ))}
              </div>
            )
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <h4 className="mb-2 flex items-center gap-1.5 font-semibold text-foreground"><Database size={13} aria-hidden />Top external imports</h4>
                {external.length === 0 ? <p className="text-muted-foreground">None recorded.</p> : (
                  <ul className="divide-y divide-border/60 font-mono">
                    {external.map(([pkg, cnt]) => (
                      <li key={pkg} className="flex justify-between py-1">
                        <span>{pkg}</span>
                        <span className="text-muted-foreground"><Num p="measured">{cnt}</Num></span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div>
                <h4 className="mb-2 font-semibold text-foreground">Unlinked / orphan files (<Num p="measured">{data.orphan_count ?? 0}</Num>)</h4>
                {(data.orphans ?? []).length === 0 ? <p className="text-muted-foreground">Every file participates in at least one internal import edge.</p> : (
                  <ul className="max-h-56 overflow-auto divide-y divide-border/60 font-mono">
                    {(data.orphans ?? []).map((fid) => (
                      <li key={fid} className="py-1">
                        <button type="button" onClick={() => onInspectFile(fid)} className="hover:text-primary hover:underline">{fid}</button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}
