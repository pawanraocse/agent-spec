import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, Cpu, ExternalLink, FlaskConical, Search, Terminal, XCircle } from "lucide-react";
import { apiGet } from "../api/client";
import { Num, Prov, Stat } from "../components/Num";
import { Badge } from "../components/ui/badge";
import { Card, CardHeader, Empty } from "../components/ui/card";
import { cn, fmtMs, relTime } from "../lib/utils";
import { SavingsHero, type SavingsOverview } from "../features/SkillSavings";
import { SavingsLedger, type Ledger } from "../features/SavingsLedger";

type Score = { hit1: number; hitk: number; mrr: number; semantic_weight?: number };
type Arm = { cases: number; correct: number; tokens_in: number; tokens_out: number; tools: number; ms: number };
type ArmRow = { correct: boolean; tokens_in: number; tokens_out: number; tools: number; ms: number; request_id?: string; answer?: string };
type Showcase = {
  requests: number; requests_total?: number;
  tokens: { avoided: number; plain_cursor: number; context_in: number; reduction_pct: number | null; billed_in: number; billed_out: number;
            cache_read: number; cache_share_pct: number | null };
  efficiency: { tools_per_request: number | null; graph_first_pct: number | null; ranged_read_pct: number | null; graph_queries: number;
                subagents: number; guard_blocks: number; median_ms: number | null; p90_ms: number | null };
  accuracy: { completed_pct: number | null; tool_error_pct: number | null; rules_pass_pct: number | null; rules_checked: number;
              review_score_avg: number | null; reviews: number };
  rag: {
    index: { ready: boolean; mode?: string; embedder?: string | null; by_kind: Record<string, { sources: number; chunks: number }>; vectors?: Record<string, number> };
    eval: { ok: boolean; ts: string; k: number; cases: number; embedder: string | null; made_by: string[]; modes: Record<string, Score>;
            examples: { q: string; expect: string; keyword_rank: number | null }[] } | null;
    history: { ts: string; label: string; cases: number; modes: Record<string, Score> }[];
    fusion: { semantic_weight: number; tuned_at: string | null; cases: number } | null;
    repos?: { ok: boolean; k: number; cases: number; all: Score; repos: Record<string, Score & { cases: number }>; searched: string[] } | null;
  };
  bench: BenchRun | null;
  skill_bench?: BenchRun | null;
  harness_bench?: HarnessBench | null;
  by_model: { model: string; requests: number; tokens_in: number; tokens_out: number; avoided: number; tools_per_request: number; median_ms: number | null; local: boolean }[];
  prompts: { trace_id: string; prompt: string; model: string; status: string; start: string; duration_ms: number | null; tools: number;
             tokens_in: number; tokens_out: number; avoided: number; guard: number; errors: number }[];
};

type HArm = { cases: number; correct: number; tools: number; graph_calls: number; cost_usd: number; cost_missing: number; seconds: number };
type HFeature = { feature: string; run_id: string; ts: string; agent: string | null; model: string | null; bare: HArm; harness: HArm;
  delta_pct: { cost_usd: number | null; tools: number | null; seconds: number | null } };
type HarnessBench = { features: HFeature[]; runs: number; treated: string };

type BenchRun = { run_id: string; ts: string; model: string; skill?: string | null; arms: Record<string, Arm | undefined>;
  cases: ({ case: number; prompt: string; expect: string[] } & Record<string, ArmRow | undefined | number | string | string[]>)[];
  runs: { run_id: string; ts: string; arms: Record<string, Arm | undefined> }[] };

const n = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toLocaleString());
const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${v}%`);
const p100 = (v: number) => `${Math.round(v * 100)}%`;

/** One metric, two arms: paired bars on a shared zero baseline, direct-labelled, hover for the exact value. */
function PairBar({ label, harness, bare, fmt, lowerIsBetter, names = ["harness", "bare"] }: { label: string; harness: number; bare: number; fmt: (v: number) => string; lowerIsBetter?: boolean; names?: readonly [string, string] }) {
  const max = Math.max(harness, bare, 1);
  const better = lowerIsBetter ? harness < bare : harness > bare;
  const delta = bare ? Math.round(((harness - bare) / bare) * 100) : null;
  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between text-xs">
        <span className="font-medium">{label}</span>
        {delta !== null && delta !== 0 && (
          <span className={cn("tabular", better ? "text-success" : "text-warning")}><Num p="measured">{delta > 0 ? `+${delta}` : delta}</Num>% vs {names[1]}</span>
        )}
      </div>
      {([[names[0], harness, "bg-primary"], [names[1], bare, "bg-muted-foreground/50"]] as const).map(([arm, v, tone]) => (
        <div key={arm} className="group flex items-center gap-2" title={`${arm}: ${fmt(v)}`}>
          <span className="w-14 shrink-0 text-[11px] text-muted-foreground">{arm}</span>
          <div className="h-3 flex-1 rounded-sm bg-muted/40">
            <div className={cn("h-3 rounded-r-[4px] transition-[width] group-hover:opacity-80", tone)} style={{ width: `${Math.max((v / max) * 100, 1.5)}%` }} />
          </div>
          <span className="w-20 shrink-0 text-right text-[11px] tabular"><Num p="measured">{fmt(v)}</Num></span>
        </div>
      ))}
    </div>
  );
}

function Bench({ b, pair = ["harness", "bare"], title, what }: { b: BenchRun; pair?: readonly [string, string]; title?: ReactNode; what?: ReactNode }) {
  const h = b.arms[pair[0]], r = b.arms[pair[1]];
  if (!h || !r) return null;
  return (
    <Card>
      <CardHeader
        title={<span className="flex items-center gap-1.5"><FlaskConical size={14} />{title ?? "Harness A/B on a free local model"}</span>}
        subtitle={<>Same <Num p="measured">{h.cases}</Num> prompts, same model (<code>{b.model}</code>), {what ?? "harness on vs off"}. Correct = the answer names the expected file. Run <time dateTime={b.ts}>{relTime(b.ts)}</time>.{h.cases < 10 ? <> <b className="text-warning">n = <Num p="measured">{h.cases}</Num>: a smoke test, not a benchmark.</b></> : null}</>}
        right={<Prov p="measured" />}
      />
      <div className="grid gap-5 p-4 md:grid-cols-2">
        <div className="space-y-4">
          <PairBar names={pair} label="Correct answers" harness={h.correct} bare={r.correct} fmt={(v) => `${v} / ${h.cases}`} />
          <PairBar names={pair} label="Tool calls" harness={h.tools} bare={r.tools} fmt={(v) => n(v)} lowerIsBetter />
        </div>
        <div className="space-y-4">
          <PairBar names={pair} label="Prompt tokens evaluated" harness={h.tokens_in} bare={r.tokens_in} fmt={(v) => n(v)} lowerIsBetter />
          <PairBar names={pair} label="Wall time" harness={h.ms} bare={r.ms} fmt={(v) => fmtMs(v)} lowerIsBetter />
        </div>
      </div>
      <div className="overflow-x-auto border-t border-border">
        <table className="w-full text-xs">
          <thead className="text-left text-muted-foreground">
            <tr><th className="px-4 py-2 font-medium">Prompt</th>{pair.map((a) => <th key={a} className="px-2 font-medium capitalize">{a}</th>)}</tr>
          </thead>
          <tbody>
            {b.cases.map((c) => (
              <tr key={c.case} className="border-t border-border align-top">
                <td className="px-4 py-2">{c.prompt}<div className="mt-0.5 text-muted-foreground">expects: {c.expect.join(", ")}</div></td>
                {pair.map((arm) => {
                  const x = c[arm] as ArmRow | undefined;
                  return (
                    <td key={arm} className="whitespace-nowrap px-2 py-2" title={x?.answer}>
                      {x ? (
                        <span className="flex items-center gap-1.5">
                          {x.correct ? <CheckCircle2 size={13} className="text-success" aria-label="correct" /> : <XCircle size={13} className="text-danger" aria-label="wrong" />}
                          <span className="tabular text-muted-foreground"><Num p="measured">{n(x.tokens_in)}</Num> tok · <Num p="measured">{x.tools}</Num> tools</span>
                          {x.request_id && <Link to={`/requests/${x.request_id}`} className="text-primary" aria-label="trace"><ExternalLink size={11} /></Link>}
                        </span>
                      ) : "—"}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function Delta({ v }: { v: number | null }) {
  if (v === null) return <Num p="measured">—</Num>;
  return <Num p="measured" className={v < 0 ? "text-emerald-600" : v > 0 ? "text-amber-600" : ""}>{v > 0 ? "+" : ""}{v}%</Num>;
}

/** The measured control arm for the graph: the same tasks with the harness off and on, per feature. */
function HarnessBenchCard({ h }: { h: HarnessBench }) {
  const graph = h.features.find((f) => f.feature === "graph");
  const usd = (v: number) => `$${v.toFixed(4)}`;
  return (
    <Card>
      <CardHeader title={<span className="flex items-center gap-1.5"><FlaskConical size={14} />Measured: harness on vs off, by task</span>}
        subtitle={<span data-figure-exempt>Same tasks, a fresh copy per chat, the agent&apos;s own billed cost. Treated arm: {h.treated}.</span>}
        right={<Prov p="measured" />} />
      {graph ? (
        <div className="px-4 pb-3 text-sm">
          Graph-navigation tasks: cost <Delta v={graph.delta_pct.cost_usd} />, tool calls <Delta v={graph.delta_pct.tools} />,
          time <Delta v={graph.delta_pct.seconds} />, correct <Num p="measured">{graph.harness.correct}/{graph.harness.cases}</Num> vs{" "}
          <Num p="measured">{graph.bare.correct}/{graph.bare.cases}</Num> bare.
        </div>
      ) : null}
      <table className="w-full text-xs">
        <thead className="text-left text-muted-foreground">
          <tr><th className="px-4 py-2 font-medium">Feature</th><th className="font-medium">Cases</th><th className="font-medium">Correct on / off</th>
            <th className="font-medium">Cost on / off</th><th className="font-medium">Δ cost</th><th className="font-medium">Δ tools</th>
            <th className="font-medium">Graph calls</th><th className="pr-4 font-medium">Run</th></tr>
        </thead>
        <tbody>
          {h.features.map((f) => (
            <tr key={f.feature} className={cn("border-t border-border", f.feature === "graph" && "bg-muted/40 font-medium")}>
              <td className="px-4 py-1.5"><code>{f.feature}</code></td>
              <td><Num p="measured">{f.bare.cases}</Num></td>
              <td><Num p="measured">{f.harness.correct}</Num> / <Num p="measured">{f.bare.correct}</Num></td>
              <td><Num p="measured">{usd(f.harness.cost_usd)}</Num> / <Num p="measured">{usd(f.bare.cost_usd)}</Num></td>
              <td><Delta v={f.delta_pct.cost_usd} /></td>
              <td><Delta v={f.delta_pct.tools} /></td>
              <td><Num p="measured">{f.harness.graph_calls}</Num></td>
              <td className="pr-4 font-mono text-muted-foreground">{f.run_id}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="px-4 py-2 text-[11px] text-muted-foreground">
        Each row is the latest run that ran that feature in both arms (<code>bin/agent-spec-cursor-bench.py --compare harness</code>).
        The whole harness against none, not a graph-only ablation.
      </div>
    </Card>
  );
}

function Rag({ rag }: { rag: Showcase["rag"] }) {
  const ev = rag.eval;
  const order = ["keyword", "semantic", "hybrid", "tuned"].filter((m) => ev?.modes[m]);
  const best = ev ? order.reduce((a, m) => (ev.modes[m].mrr > ev.modes[a].mrr ? m : a), order[0]) : null;
  const chunks = Object.values(rag.index.by_kind || {}).reduce((s, k) => s + k.chunks, 0);
  const vectors = Object.values(rag.index.vectors || {}).reduce((s, v) => Math.max(s, v), 0);
  return (
    <Card>
      <CardHeader
        title={<span className="flex items-center gap-1.5"><Search size={14} />RAG: measured retrieval accuracy</span>}
        subtitle={ev ? <><Num p="measured">{ev.cases}</Num> golden questions written by {ev.made_by.join(", ")} without naming the file; does search return it? hit@<Num p="measured">{ev.k}</Num> = in the top <Num p="measured">{ev.k}</Num> files.</> : "No eval yet."}
        right={<Prov p="measured" />}
      />
      <div className="grid gap-4 p-4 lg:grid-cols-[1fr_260px]">
        {ev ? (
          <table className="w-full text-xs">
            <thead className="text-left text-muted-foreground">
              <tr><th className="py-1 font-medium">Mode</th><th className="font-medium">hit@<Num p="measured">{1}</Num></th><th className="font-medium">hit@<Num p="measured">{ev.k}</Num></th><th className="font-medium">MRR</th></tr>
            </thead>
            <tbody>
              {order.map((m) => (
                <tr key={m} className={cn("border-t border-border", m === best && "font-semibold")}>
                  <td className="py-1.5">
                    {m === "tuned" ? <>tuned fusion (semantic ×<Num p="measured">{ev.modes[m].semantic_weight}</Num>)</> : m}
                    {m === best && <Badge tone="success" className="ml-2">best</Badge>}
                  </td>
                  <td className="tabular"><Num p="measured">{p100(ev.modes[m].hit1)}</Num></td>
                  <td className="tabular"><Num p="measured">{p100(ev.modes[m].hitk)}</Num></td>
                  <td className="tabular"><Num p="measured">{ev.modes[m].mrr.toFixed(3)}</Num></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty title="Run the RAG eval" hint={<code>agent-spec-platform.py rag-eval --build</code>} />}
        {rag.repos?.ok ? (
          <table className="w-full text-xs lg:col-span-1" data-testid="rag-repos">
            <caption className="pb-1 text-left text-muted-foreground">
              Across the mesh: <Num p="measured">{rag.repos.cases}</Num> questions answered in another repo, searched over <Num p="measured">{rag.repos.searched.length}</Num> indexes
            </caption>
            <thead className="text-left text-muted-foreground">
              <tr><th className="py-1 font-medium">Answer in</th><th className="font-medium">hit@<Num p="measured">{1}</Num></th><th className="font-medium">hit@<Num p="measured">{rag.repos.k}</Num></th><th className="font-medium">MRR</th></tr>
            </thead>
            <tbody>
              {[...Object.entries(rag.repos.repos), ["all repos", rag.repos.all] as const].map(([rid, sc]) => (
                <tr key={rid} className={cn("border-t border-border", rid === "all repos" && "font-semibold")}>
                  <td className="py-1.5">{rid}</td>
                  <td className="tabular"><Num p="measured">{p100(sc.hit1)}</Num></td>
                  <td className="tabular"><Num p="measured">{p100(sc.hitk)}</Num></td>
                  <td className="tabular"><Num p="measured">{sc.mrr.toFixed(3)}</Num></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
        <div className="space-y-2 text-xs">
          <div className="flex justify-between"><span className="text-muted-foreground">Indexed chunks</span><span className="tabular"><Num p="measured">{n(chunks)}</Num></span></div>
          <div className="flex justify-between"><span className="text-muted-foreground">Embedded</span><span className="tabular"><Num p="measured">{n(vectors)}</Num></span></div>
          <div className="flex justify-between"><span className="text-muted-foreground">Embedder</span><span className="truncate pl-2 font-mono">{rag.index.embedder ?? "off (keyword)"}</span></div>
          <div className="flex justify-between"><span className="text-muted-foreground">Search uses</span><span>{rag.fusion?.tuned_at ? <>semantic ×<Num p="measured">{rag.fusion.semantic_weight}</Num> (self-tuned)</> : "plain RRF"}</span></div>
          {Object.entries(rag.index.by_kind || {}).map(([k, v]) => (
            <div key={k} className="flex justify-between text-muted-foreground"><span>· {k}</span><span className="tabular"><Num p="measured">{n(v.chunks)}</Num></span></div>
          ))}
        </div>
      </div>
      {rag.history.length > 1 && (
        <div className="border-t border-border px-4 py-3">
          <p className="mb-2 text-[11px] uppercase tracking-wide text-muted-foreground">Accuracy over our changes (best mode MRR)</p>
          <ol className="space-y-1 text-xs">
            {rag.history.map((h, i) => {
              const top = Math.max(...Object.values(h.modes).map((s) => s.mrr));
              return (
                <li key={i} className="flex items-center gap-2" title={Object.entries(h.modes).map(([m, s]) => `${m}: MRR ${s.mrr}`).join(" · ")}>
                  <span className="w-5 text-muted-foreground" data-figure-exempt>{i + 1}.</span>
                  <div className="h-2.5 w-40 rounded-sm bg-muted/40"><div className="h-2.5 rounded-r-[4px] bg-primary" style={{ width: `${top * 100}%` }} /></div>
                  <span className="w-12 tabular"><Num p="measured">{top.toFixed(3)}</Num></span>
                  <span className="truncate text-muted-foreground">{h.label} · <Num p="measured">{h.cases}</Num> cases</span>
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </Card>
  );
}

/** A new project has no traces yet: say how to get some instead of a page of zeros. */
function FirstRun({ rag }: { rag: Showcase["rag"] }) {
  const step = "flex gap-3 rounded-md border border-border p-3";
  const num = "flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-primary/15 text-[11px] font-semibold text-primary";
  return (
    <div className="mx-auto max-w-3xl space-y-5 p-4 sm:p-6">
      <div className="border-b border-border pb-4">
        <h1 className="text-xl font-semibold">No traced requests yet</h1>
        <p className="mt-0.5 text-xs text-muted-foreground">This page fills in from real Cursor chats in this project. Every number it shows is labelled measured, estimated or AI-judged.</p>
      </div>
      <Card className="space-y-2 p-4 text-xs">
        <div className={step}><span className={num}>1</span><div><b>Open this folder in Cursor</b> with <b>Settings › Hooks</b> on, and start a chat. Each request appears under <Link to="/requests" className="text-primary">Activity</Link> as it runs; no restart needed.</div></div>
        <div className={step}><span className={num}>2</span><div><b>No Cursor plan?</b> From the agent-spec clone, <code>bin/agent-spec-live.py --project &lt;this folder&gt;</code> runs the same harness on a free local Ollama model, and <Link to="/console" className="text-primary">Index › Run the agent</Link> traces each run here.</div></div>
        <div className={step}><span className={num}>3</span><div><b>Just looking?</b> In the agent-spec clone, <code>bash examples/mesh-demo/demo-setup.sh</code> builds a three-repo demo and replays a recorded Cursor chat through the real hooks; it prints the dashboard command to open it.</div></div>
      </Card>
      <Rag rag={rag} />
    </div>
  );
}

export function Showcase() {
  const q = useQuery({ queryKey: ["showcase"], queryFn: () => apiGet<Showcase>("/api/showcase"), refetchInterval: 15000 });
  const sv = useQuery({ queryKey: ["skill-savings"], queryFn: () => apiGet<SavingsOverview>("/api/skill-savings"), refetchInterval: 15000 });
  const lg = useQuery({ queryKey: ["savings-ledger"], queryFn: () => apiGet<Ledger>("/api/savings/ledger"), refetchInterval: 30000 });
  const d = q.data;
  if (q.isLoading) return <div className="p-6 text-sm text-muted-foreground">Loading…</div>;
  if (!d) return <div className="p-6"><Empty title="Showcase unavailable" hint={String(q.error ?? "")} /></div>;
  const t = d.tokens, e = d.efficiency, a = d.accuracy;
  if (d.requests === 0) return <FirstRun rag={d.rag} />;
  return (
    <div className="mx-auto max-w-6xl space-y-5 p-4 sm:p-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-semibold">What the harness changes</h1>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {d.requests_total && d.requests_total > d.requests
              ? <>Per-request figures cover the newest <Num p="measured">{d.requests}</Num> of <Num p="measured">{d.requests_total}</Num> requests; the savings total covers all of them.</>
              : <><Num p="measured">{d.requests}</Num> requests.</>}{" "}Every number is labelled measured, estimated or AI-judged.
          </p>
        </div>
        <Link to="/console" className="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:bg-primary/90">
          <Terminal size={13} />Try it in the Console<ArrowRight size={13} />
        </Link>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-5">
        {t.cache_share_pct === null || t.cache_share_pct === undefined
          ? <Stat label="Requests completed" value={pct(a.completed_pct)} p="measured" hint="ended with a stop event" />
          : <Stat label="Cache-read share" value={pct(t.cache_share_pct)} p="measured" hint={<span data-figure-exempt>of billed input, re-sent at 0.1×</span>} />}
        <Stat label="Harness rules pass" value={pct(a.rules_pass_pct)} p="measured" hint={<><Num p="measured">{n(a.rules_checked)}</Num> checks</>} />
        <Stat label="Ranged reads" value={pct(e.ranged_read_pct)} p="measured" hint="of file reads" />
        <Stat label="Tool error rate" value={pct(a.tool_error_pct)} p="measured" hint={<><Num p="measured">{n(e.guard_blocks)}</Num> guard blocks</>} />
        <Stat label="Median request" value={fmtMs(e.median_ms)} p="measured" hint={<>p90 <Num p="measured">{fmtMs(e.p90_ms)}</Num></>} />
      </div>

      <SavingsHero o={sv.data} />
      <SavingsLedger l={lg.data} />

      {d.skill_bench?.skill ? (
        <Bench b={d.skill_bench} pair={["skill", "plain"]}
          title={<>Measured: does <code>/{d.skill_bench.skill}</code> pay for itself?</>}
          what={<>harness on in both arms, the skill loaded in one. The skill text is re-sent on every model call; on short questions it can only add cost</>} />
      ) : null}

      {d.bench ? <Bench b={d.bench} /> : (
        <Card className="p-4 text-xs text-muted-foreground">No A/B run yet: <code>bin/agent-spec-bench.py</code> runs the same prompts with the harness on and off.</Card>
      )}

      {d.harness_bench ? <HarnessBenchCard h={d.harness_bench} /> : null}

      <Rag rag={d.rag} />

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title={<span className="flex items-center gap-1.5"><Cpu size={14} />By model</span>} subtitle={<span data-figure-exempt>Local Ollama runs cost $0 and never leave the machine.</span>} right={<Prov p="measured" />} />
          <table className="w-full text-xs">
            <thead className="text-left text-muted-foreground">
              <tr><th className="px-4 py-2 font-medium">Model</th><th className="font-medium">Req</th><th className="font-medium">Tools/req</th><th className="font-medium">Avoided</th><th className="pr-4 font-medium">Median</th></tr>
            </thead>
            <tbody>
              {d.by_model.map((m) => (
                <tr key={m.model} className="border-t border-border">
                  <td className="px-4 py-1.5 font-mono">{m.model}{m.local && <Badge tone="success" className="ml-2">local</Badge>}</td>
                  <td className="tabular"><Num p="measured">{m.requests}</Num></td>
                  <td className="tabular"><Num p="measured">{m.tools_per_request}</Num></td>
                  <td className="tabular"><Num p="estimated">{n(m.avoided)}</Num></td>
                  <td className="pr-4 tabular"><Num p="measured">{fmtMs(m.median_ms)}</Num></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <Card>
          <CardHeader title="Token ledger" subtitle={<>Newest <Num p="measured">{d.requests}</Num> requests. Billed counts come from the hooks; the rest is estimated. The all-time total is in the savings panel above.</>} />
          <div className="space-y-2 p-4 text-xs">
            {([
              ["Billed input", t.billed_in, "measured"], ["of which cache reads", t.cache_read, "measured"], ["Billed output", t.billed_out, "measured"],
              ["Context the harness let in", t.context_in, "estimated"], ["Plain-Cursor equivalent", t.plain_cursor, "estimated"],
              ["Kept out in these requests", t.avoided, "estimated"],
            ] as const).map(([label, v, p]) => (
              <div key={label} className="flex items-center justify-between gap-2 border-b border-border/50 pb-1.5">
                <span className="text-muted-foreground">{label}</span>
                <span className="flex items-center gap-2"><span className="tabular"><Num p={p}>{n(v)}</Num></span><Prov p={p} /></span>
              </div>
            ))}
          </div>
        </Card>
      </div>

      <Card>
        <CardHeader title="Latest prompts" subtitle="Each row links to its full trace: tools, rules, injected memory, tokens." />
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-left text-muted-foreground">
              <tr><th className="px-4 py-2 font-medium">Prompt</th><th className="font-medium">Model</th><th className="font-medium">Tools</th><th className="font-medium">Tokens in</th><th className="font-medium">Avoided</th><th className="pr-4 font-medium">Time</th></tr>
            </thead>
            <tbody>
              {d.prompts.map((r) => (
                <tr key={r.trace_id} className="border-t border-border">
                  <td className="max-w-[420px] truncate px-4 py-1.5">
                    <Link to={`/requests/${r.trace_id}`} className="hover:text-primary hover:underline">{r.prompt || <span className="text-muted-foreground">(no prompt recorded)</span>}</Link>
                  </td>
                  <td className="whitespace-nowrap font-mono">{r.model}</td>
                  <td className="tabular"><Num p="measured">{r.tools}</Num>{r.guard ? <span className="text-warning"> · <Num p="measured">{r.guard}</Num> blocked</span> : null}</td>
                  <td className="tabular"><Num p="measured">{n(r.tokens_in)}</Num></td>
                  <td className="tabular"><Num p="estimated">{n(r.avoided)}</Num></td>
                  <td className="whitespace-nowrap pr-4 tabular"><Num p="measured">{fmtMs(r.duration_ms)}</Num> · <time dateTime={r.start}>{relTime(r.start)}</time></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
