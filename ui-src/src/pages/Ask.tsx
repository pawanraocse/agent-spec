import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, FileCode2, FileText, History, Lightbulb, ScrollText, Search, Sparkles, Star } from "lucide-react";
import { apiGet, apiPost } from "../api/client";
import { Num, Prov } from "../components/Num";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Card, CardHeader, Empty } from "../components/ui/card";
import { cn, copyText, relTime } from "../lib/utils";

export type Kind = "code" | "doc" | "rule" | "memory" | "request" | "review";
export type Hit = {
  chunk_id: number | string; repo?: string; kind: Kind; source: string; ref: string; title: string; start_line?: number | null; end_line?: number | null;
  session_id?: string | null; ts?: string | null; snippet?: string; matched_by: string[]; rrf: number; bm25?: number; cosine?: number;
};
export type AskResult = {
  query: string; mode: "keyword" | "hybrid"; hits: Hit[]; warnings: string[]; related?: { path: string; relation: string }[];
  cursor_prompt?: string; answer?: Answer | null;
  answer_model?: AnswerModel;
  graph?: { path: string; role: "match" | "neighbour"; dependents: number }[];
};
export type Answer = { text: string; model: string; cited: number[]; uncited: boolean; fallback_from?: string | null; invalid_cites?: number[]; phantoms?: string[] };
export type Freshness = { indexed: boolean; ts?: string | null; age_s?: number | null; head?: string | null; current_head?: string | null; drift?: boolean; stale: boolean; reason?: string | null };
export type MeshRepo = { repo_id: string; path: string; hub: boolean; indexed: boolean; freshness?: Freshness };

/** "3h", "2d": how old a repo's Ask index is. */
export function indexAge(s?: number | null): string {
  if (s == null) return "age unknown";
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m`;
  if (s < 86400) return `${Math.round(s / 3600)}h`;
  return `${Math.round(s / 86400)}d`;
}

/** H-078: each stale repo index with why and a Rebuild that re-runs its ingest (an automation row). */
export function RepoFreshness({ repos }: { repos: MeshRepo[] }) {
  const qc = useQueryClient();
  const rebuild = useMutation({
    mutationFn: (repo_id: string) => apiPost<{ ok: boolean; output: string[] }>("/api/search/repos/rebuild", { repo_id }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["search-repos"] }),
  });
  const stale = repos.filter((r) => r.freshness?.stale);
  if (!stale.length) return null;
  return (
    <ul className="space-y-1 rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-[11px]" aria-label="Stale repository indexes">
      {stale.map((r) => (
        <li key={r.repo_id} className="flex flex-wrap items-center gap-2">
          <span className="font-medium text-warning">{r.repo_id}</span>
          <span className="text-muted-foreground">
            {r.freshness?.reason}
            {r.freshness?.indexed ? <> · index <Num p="measured">{indexAge(r.freshness.age_s)}</Num> old</> : null}
            {r.freshness?.drift ? <> · built at <code>{r.freshness.head}</code>, HEAD now <code>{r.freshness.current_head}</code></> : null}
          </span>
          <button type="button" className="ml-auto rounded border border-border px-2 py-0.5 hover:bg-muted disabled:opacity-50"
            disabled={rebuild.isPending} onClick={() => rebuild.mutate(r.repo_id)}>
            {rebuild.isPending && rebuild.variables === r.repo_id ? "Rebuilding…" : "Rebuild"}
          </button>
        </li>
      ))}
      {rebuild.data && !rebuild.data.ok ? <li className="text-danger">Rebuild failed: {rebuild.data.output.join(" ")}</li> : null}
    </ul>
  );
}
export type AnswerModel = {
  provider: "auto" | "cursor" | "ollama" | "none"; cursor: boolean; cursor_model?: string | null; cursor_down?: string | null; ollama?: string | null;
};
export type IndexStatus = {
  ready: boolean; mode?: string; embedder?: string | null; by_kind: Record<string, { sources: number; chunks: number }>;
  vectors?: Record<string, number>; last?: { ts: string; indexed: number; unchanged: number; removed: number } | null;
};

const KINDS: { id: Kind; label: string; icon: typeof FileCode2 }[] = [
  { id: "code", label: "Code", icon: FileCode2 },
  { id: "doc", label: "Docs", icon: FileText },
  { id: "rule", label: "Rules & skills", icon: ScrollText },
  { id: "memory", label: "Memory", icon: Lightbulb },
  { id: "request", label: "Past requests", icon: History },
  { id: "review", label: "Reviews", icon: Star },
];
const ICON = Object.fromEntries(KINDS.map((k) => [k.id, k.icon])) as Record<Kind, typeof FileCode2>;
const SINCE: [string, string][] = [["", "Any time"], ["1", "Past day"], ["7", "Past week"], ["30", "Past month"]];
const EXAMPLES = [
  "What changed in the last session?",
  "Why was the hook event spine built this way?",
  "Which skills were used to build the dashboard?",
  "Have we implemented retry handling before?",
  "Why did the previous request fail?",
];

function sinceIso(days: string): string | undefined {
  return days ? new Date(Date.now() - Number(days) * 86_400_000).toISOString() : undefined;
}

/** `[[term]]` marks from FTS5 snippet() become <mark>. Text stays text: no HTML is injected. */
function Snippet({ text }: { text?: string }) {
  if (!text) return null;
  const parts = text.split(/(\[\[.*?\]\])/g);
  return (
    <p className="mt-1 line-clamp-3 whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-muted-foreground">
      {parts.map((p, i) => (p.startsWith("[[") ? <mark key={i} className="rounded bg-primary/15 px-0.5 text-foreground">{p.slice(2, -2)}</mark> : p))}
    </p>
  );
}

/** Doc titles arrive as "file — file — heading" when the doc's H1 is its file name. */
function cleanTitle(t: string): string {
  return t.split(" — ").filter((part, i, all) => i === 0 || part !== all[i - 1]).join(" — ");
}

/** Answer prose with each [n] as a button that scrolls to source n; a number with no source is struck out. */
function CitedText({ text, sources }: { text: string; sources: number }) {
  const parts = text.split(/(\[\d+\])/g);
  return (
    <>
      {parts.map((p, i) => {
        const m = /^\[(\d+)\]$/.exec(p);
        if (!m) return <span key={i}>{p}</span>;
        const n = Number(m[1]);
        if (n < 1 || n > sources) return <span key={i} className="font-mono text-danger line-through" title="Cites a source that was never given">{p}</span>;
        return (
          <button key={i} type="button" title={`Jump to source ${n}`}
            onClick={() => document.getElementById(`src-${n}`)?.scrollIntoView({ behavior: "smooth", block: "center" })}
            className="mx-0.5 rounded bg-primary/15 px-1 font-mono text-[11px] text-primary hover:bg-primary/25">{n}</button>
        );
      })}
    </>
  );
}

/** Measured facts about the answer's citations and names: how many sources it cites, whether any
 *  citation is invented, and which backticked names the repo does not have (H-063).
 *  It cannot say the answer is right; the reader checks that by clicking a citation. */
function Grounding({ cited, total, invalid, phantoms }: { cited: number; total: number; invalid: number; phantoms: string[] }) {
  const ok = cited > 0 && invalid === 0 && phantoms.length === 0;
  return (
    <div className="flex flex-wrap items-center gap-3 border-t border-border px-4 py-2 text-[11px]">
      <span className={ok ? "text-success" : invalid ? "text-danger" : "text-warning"}
        title="Checks that each [n] names a source that was given; it does not judge whether the answer is right">
        {ok ? "Every citation and name resolves" : invalid ? "Cites sources that were never given" : cited ? "Names things the repo does not have" : "No citations"}</span>
      <span className="text-muted-foreground">cites <Num p="measured">{cited}</Num> of <Num p="measured">{total}</Num> sources</span>
      <span className={invalid ? "text-danger" : "text-muted-foreground"}><Num p="measured">{invalid}</Num> invented citations</span>
      <span className={phantoms.length ? "text-danger" : "text-muted-foreground"}
        title="Backticked paths and identifiers looked up in the graph, the files and the index">
        <Num p="measured">{phantoms.length}</Num> names not in the repo
        {phantoms.length ? <>: {phantoms.map((n) => <code key={n} className="ml-1 rounded bg-danger/10 px-1 font-mono">{n}</code>)}</> : null}
      </span>
      <span className="ml-auto text-muted-foreground">click a number to check its source</span>
    </div>
  );
}

/** Why an answer is unverified (H-064): no valid citation, an invented citation, or a phantom name.
 *  Measured checks only; an empty list does not mean the answer is right. */
export function unverifiedReasons(a: Answer): string[] {
  const out: string[] = [];
  if (!a.cited.length) out.push("cites no source");
  if (a.invalid_cites?.length) out.push(`${a.invalid_cites.length} invented citation${a.invalid_cites.length === 1 ? "" : "s"}`);
  if (a.phantoms?.length) out.push(`${a.phantoms.length} name${a.phantoms.length === 1 ? "" : "s"} not in the repo`);
  return out;
}

/** The model's answer. An unverified one stays collapsed until the reader asks to see it anyway. */
export function AnswerCard({ answer, sources }: { answer: Answer; sources: number }) {
  const reasons = unverifiedReasons(answer);
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [answer.text]);
  const shown = reasons.length === 0 || open;
  return (
    <Card>
      <CardHeader title="Answer" subtitle={<span className="font-mono">{answer.model} · from the sources below only</span>} right={<Prov p="ai_judged" />} />
      {answer.fallback_from ? <p className="px-4 pb-2 text-xs text-warning">Fallback answer: {answer.fallback_from}</p> : null}
      {reasons.length ? (
        <div className="flex flex-wrap items-center gap-2 px-4 pb-3 text-xs text-warning">
          <span>Unverified: {reasons.join(", ")}.</span>
          <Button size="sm" variant="outline" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
            {open ? "Hide answer" : "Unverified: show anyway"}
          </Button>
        </div>
      ) : null}
      {shown ? <div className="whitespace-pre-wrap px-4 pb-4 text-sm leading-relaxed"><CitedText text={answer.text} sources={sources} /></div> : null}
      <Grounding cited={answer.cited.length} total={sources} invalid={answer.invalid_cites?.length ?? 0} phantoms={answer.phantoms ?? []} />
    </Card>
  );
}

const KIND_LABEL: Record<Kind, string> = { code: "code", doc: "docs", rule: "rules", memory: "memory", request: "past requests", review: "reviews" };

/** What the harness put in front of the answer model, beyond the question: indexed passages by
 *  kind, the Graphify map of the code, and the one rule it answers under. */
function ModelSaw({ r }: { r: AskResult }) {
  const byKind = r.hits.reduce<Partial<Record<Kind, number>>>((m, h) => ({ ...m, [h.kind]: (m[h.kind] ?? 0) + 1 }), {});
  const fromGraph = r.hits.filter((h) => h.matched_by.some((m) => m.startsWith("graph:"))).length;
  return (
    <Card>
      <CardHeader title="What the model was given" subtitle="Beyond your question: the project's own context, picked locally before the model ran." right={<Prov p="measured" />} />
      <div className="grid gap-4 px-4 pb-4 md:grid-cols-3">
        <div>
          <div className="metric text-2xl font-semibold"><Num p="measured">{r.hits.length}</Num></div>
          <div className="text-xs text-muted-foreground">numbered sources</div>
          <div className="mt-2 flex flex-wrap gap-1">
            {(Object.entries(byKind) as [Kind, number][]).map(([k, n]) => <Badge key={k}>{n} {KIND_LABEL[k]}</Badge>)}
            {fromGraph ? <Badge tone="accent">{fromGraph} added by the graph</Badge> : null}
          </div>
        </div>
        <div>
          <div className="metric text-2xl font-semibold"><Num p="measured">{r.graph?.length ?? 0}</Num></div>
          <div className="text-xs text-muted-foreground">files on the import-graph map</div>
          <ul className="mt-2 space-y-0.5">
            {(r.graph ?? []).slice(0, 4).map((g) => (
              <li key={g.path} className="flex items-center gap-2 text-[11px]">
                <span className={cn("rounded px-1 font-mono", g.role === "match" ? "bg-primary/15 text-primary" : "bg-muted text-muted-foreground")}>{g.role}</span>
                <span className="truncate font-mono" title={`${g.path} · ${g.dependents} dependents`}>{g.path}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <div className="text-xs font-medium">The rule it answers under</div>
          <p className="mt-1 text-xs text-muted-foreground">Use only the numbered sources, cite every claim with [n], say so when the sources do not answer, never invent paths, functions or session events.</p>
        </div>
      </div>
    </Card>
  );
}

function HitRow({ h, n, cited }: { h: Hit; n: number; cited?: boolean }) {
  const Icon = ICON[h.kind] ?? FileText;
  const [copied, setCopied] = useState(false);
  const title = cleanTitle(h.title);
  const target = h.kind === "request" ? `/requests/${encodeURIComponent(h.ref)}` : h.kind === "review" && h.session_id ? `/chats/${encodeURIComponent(h.session_id)}` : null;
  const local = h.kind === "request" || h.kind === "review" ? `${h.kind} ${h.ref}` : h.ref;
  const where = h.repo ? `${h.repo}:${local}` : local;
  return (
    <li id={`src-${n}`} className={cn("scroll-mt-4 px-4 py-3", cited && "border-l-2 border-primary bg-primary/5")}>
      <div className="flex items-center gap-2 text-xs">
        <span className={cn("w-6 shrink-0 font-mono", cited ? "text-primary" : "text-muted-foreground")}>[{n}]</span>
        <Icon size={14} className="shrink-0 text-muted-foreground" aria-hidden />
        {target ? <Link to={target} className="truncate font-medium hover:text-primary hover:underline" title={title}>{title}</Link> : <span className="truncate font-medium" title={title}>{title}</span>}
        <span className="ml-auto flex shrink-0 items-center gap-1">
          {h.repo ? <Badge tone="accent">{h.repo}</Badge> : null}
          {h.matched_by.map((m) => <Badge key={m} tone={m === "semantic" ? "accent" : "primary"}>{m}</Badge>)}
        </span>
      </div>
      <div className="ml-8 mt-0.5 flex items-center gap-2">
        <button type="button" className="truncate font-mono text-[10px] text-muted-foreground hover:text-foreground" title="Copy citation" onClick={async () => { if (await copyText(where)) { setCopied(true); setTimeout(() => setCopied(false), 1200); } }}>{where}</button>
        {copied ? <span className="text-[10px] text-success" role="status">copied</span> : null}
        {h.ts && (h.kind === "request" || h.kind === "review") ? <time dateTime={h.ts} className="text-[10px] text-muted-foreground">{relTime(h.ts)}</time> : null}
      </div>
      <div className="ml-8"><Snippet text={h.snippet} /></div>
    </li>
  );
}

function noModelHint(m?: AnswerModel): string {
  if (m?.provider === "none") return "No answer is generated here: AGENT_SPEC_LLM=none.";
  if (!m?.cursor && !m?.ollama) return "No answer model found: install and log in to cursor-agent, or start a local Ollama chat model.";
  return "The answer model did not respond; see the warning below.";
}

/** PI-005: ask the project. Retrieval over the local index is shown as Measured sources with
 *  citations. The answer comes from cursor-agent (read-only ask mode), else the local Ollama,
 *  and is labelled with the model that wrote it and why Cursor was skipped. With no model
 *  (AGENT_SPEC_LLM=none) the question and sources go to Cursor through /agent-spec-ask. */
export function Ask() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const [draft, setDraft] = useState(q);
  const [kinds, setKinds] = useState<Kind[]>([]);
  const [since, setSince] = useState("");
  // "" = this repo, "all", or one repo id; in the URL so a shared or back-navigated link keeps it
  const scope = params.get("repos") ?? "";
  const setScope = (v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set("repos", v); else next.delete("repos");
    setParams(next);
  };
  const [copied, setCopied] = useState(false);
  useEffect(() => setDraft(q), [q]);

  const status = useQuery({ queryKey: ["index"], queryFn: () => apiGet<IndexStatus>("/api/index"), refetchInterval: 60_000 });
  const mesh = useQuery({ queryKey: ["search-repos"], queryFn: () => apiGet<{ repos: MeshRepo[] }>("/api/search/repos"), staleTime: 60_000 });
  const repos = mesh.data?.repos ?? [];
  const qs = new URLSearchParams({ q, limit: "10" });
  if (kinds.length) qs.set("kind", kinds.join(","));
  const s = sinceIso(since);
  if (s) qs.set("since", s);
  if (scope) qs.set("repos", scope);
  const result = useQuery({ queryKey: ["ask", q, kinds, since, scope], enabled: q.length > 0, queryFn: () => apiGet<AskResult>(`/api/ask?${qs}`) });

  const submit = (text: string) => {
    const next: Record<string, string> = text.trim() ? { q: text.trim() } : {};
    if (scope) next.repos = scope;
    setParams(next);
  };
  const toggle = (k: Kind) => setKinds((cur) => (cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k]));
  const st = status.data;
  const r = result.data;
  const total = st ? Object.values(st.by_kind).reduce((a, b) => a + b.chunks, 0) : 0;

  return (
    <div className="mx-auto max-w-5xl space-y-5 p-6">
      <form onSubmit={(e) => { e.preventDefault(); submit(draft); }} className="space-y-3">
        <div className="flex items-center gap-2 rounded-xl border border-border bg-card px-3 focus-within:ring-2 focus-within:ring-primary/40">
          <Search size={16} className="text-muted-foreground" aria-hidden />
          <input aria-label="Ask about this project" value={draft} onChange={(e) => setDraft(e.target.value)} autoFocus
            placeholder="Ask about the code, the docs, or what Cursor did in past sessions…" className="h-12 w-full bg-transparent text-sm outline-none" />
          <Button type="submit" size="sm" disabled={!draft.trim()}>Ask</Button>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {KINDS.map((k) => (
            <button key={k.id} type="button" onClick={() => toggle(k.id)} aria-pressed={kinds.includes(k.id)}
              className={cn("inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs ring-1 ring-inset",
                kinds.includes(k.id) ? "bg-primary/10 text-primary ring-primary/40" : "text-muted-foreground ring-border hover:bg-muted")}>
              <k.icon size={12} aria-hidden />{k.label}
              {st?.by_kind[k.id] ? <Num p="measured" className="text-[10px] opacity-70">{st.by_kind[k.id].sources}</Num> : null}
            </button>
          ))}
          {repos.length > 1 ? (
            <select aria-label="Repositories" value={scope} onChange={(e) => setScope(e.target.value)} className="ml-auto h-7 rounded-md border border-border bg-card px-2 text-xs">
              <option value="">This repo</option>
              <option value="all">All {repos.length} repos</option>
              {repos.filter((x) => !x.hub).map((x) => (
                <option key={x.repo_id} value={x.repo_id} disabled={!x.indexed}>
                  {x.repo_id}{x.indexed ? ` · ${indexAge(x.freshness?.age_s)}${x.freshness?.stale ? " · stale" : ""}` : " (no index)"}
                </option>
              ))}
            </select>
          ) : null}
          <select aria-label="Time range" value={since} onChange={(e) => setSince(e.target.value)} className={cn(repos.length > 1 ? "" : "ml-auto", "h-7 rounded-md border border-border bg-card px-2 text-xs")}>
            {SINCE.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
        {repos.length > 1 ? <RepoFreshness repos={repos} /> : null}
        <p className="text-[11px] text-muted-foreground">
          {st?.ready ? (
            <>Local index: <Num p="measured">{total}</Num> passages from <Num p="measured">{Object.values(st.by_kind).reduce((a, b) => a + b.sources, 0)}</Num> sources ·
              {" "}<span className="font-medium">{st.mode === "hybrid" ? `keyword + semantic (${st.embedder})` : "keyword (BM25); semantic turns on by itself once the index has vectors and Ollama serves that model (agent-spec-live.py embeds them)"}</span>
              {st.last ? <> · updated <time dateTime={st.last.ts}>{relTime(st.last.ts)}</time></> : null} · the index stays on this machine; a cursor-agent answer sends the question and redacted sources to Cursor</>
          ) : status.isLoading ? "Loading index…" : "The index is empty. It builds in the background while the dashboard runs, or run: agent-spec-platform.py ingest index"}
        </p>
      </form>

      {!q ? (
        <Card>
          <CardHeader title="Try a question" subtitle="Answers come from this project's code, docs, rules, memory and its recorded Cursor requests." />
          <ul className="divide-y divide-border">
            {EXAMPLES.map((e) => (
              <li key={e}><button type="button" onClick={() => submit(e)} className="flex w-full items-center gap-2 px-4 py-2.5 text-left text-sm hover:bg-muted/50"><Sparkles size={13} className="text-accent" aria-hidden />{e}</button></li>
            ))}
          </ul>
        </Card>
      ) : result.isLoading ? (
        <p className="text-xs text-muted-foreground">Searching the index, then asking the answer model (cursor-agent can take up to a minute)…</p>
      ) : result.isError || !r ? (
        <Empty title="Search failed" hint={String(result.error ?? "")} />
      ) : (
        <>
          {r.answer ? (
            <AnswerCard answer={r.answer} sources={r.hits.length} />
          ) : r.hits.length ? (
            <Card>
              <div className="flex flex-wrap items-center gap-3 px-4 py-3">
                <div className="min-w-0 flex-1 text-xs">
                  <div className="font-medium">Get a cited answer from Cursor</div>
                  <p className="text-muted-foreground">Paste into Cursor: the agent reads these sources with <span className="font-mono">/agent-spec-ask</span> and answers with citations. {noModelHint(r.answer_model)}</p>
                </div>
                <Button size="sm" onClick={async () => { if (r.cursor_prompt && await copyText(r.cursor_prompt)) { setCopied(true); setTimeout(() => setCopied(false), 1500); } }}>
                  <Copy size={12} />{copied ? "Copied" : "Copy prompt for Cursor"}
                </Button>
              </div>
            </Card>
          ) : null}

          {r.answer ? <ModelSaw r={r} /> : null}

          {r.warnings.map((w) => <p key={w} className="text-xs text-warning">{w}</p>)}

          <Card>
            <CardHeader title="Sources" subtitle={<>Ranked by {r.mode === "hybrid" ? "reciprocal rank fusion of BM25 and embedding similarity" : "BM25 over text and split identifiers"}</>}
              right={<span className="flex items-center gap-2"><Num p="measured" className="text-xs">{r.hits.length}</Num><Prov p="measured" /></span>} />
            {r.hits.length ? <ul className="divide-y divide-border">{r.hits.map((h, i) => <HitRow key={h.chunk_id} h={h} n={i + 1} cited={r.answer?.cited.includes(i + 1)} />)}</ul> : (
              <Empty title="Nothing matched" hint="Try different words, remove a filter, or widen the time range." />
            )}
          </Card>

          {r.related?.length ? (
            <Card>
              <CardHeader title="Related by the import graph" subtitle="Files one import away from the matching code (Graphify, exact)." right={<Prov p="measured" />} />
              <ul className="flex flex-wrap gap-2 px-4 pb-4">
                {r.related.map((x) => <li key={x.path}><Badge title={x.relation}>{x.path}</Badge></li>)}
              </ul>
            </Card>
          ) : null}
        </>
      )}
    </div>
  );
}
