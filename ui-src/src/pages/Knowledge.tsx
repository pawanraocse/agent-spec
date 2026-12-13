import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, Check, History, MessageSquare, Pencil, Play, Plus, RotateCcw, Scissors, Search, Sparkles, Trash2, Undo2, X } from "lucide-react";
import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { apiGet, apiPost } from "../api/client";
import { Num } from "../components/Num";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Card, CardHeader, Empty } from "../components/ui/card";
import { cn, pl } from "../lib/utils";
import { InlineCode } from "../components/InlineCode";
import { PageSkeleton } from "../components/ui/skeleton";

export type FactItem = {
  fact_id: string;
  type: string;
  subject: string;
  body?: string;
  status?: string;
  scope?: "local" | "team";
  created?: string;
  updated?: string;
  expires?: string | null;
  addresses?: string | null;
  source?: string | null;
  confidence?: string | null;
  supersedes?: string | null;
  merges?: string | null;
  path?: string;
  bytes?: number;
  injections_count?: number;
  injections_weekly?: number[];
  hits?: number;
  last_hit?: string | null;
  recurrence?: string | null;
  files?: string[];
};
type AppliedAction = { op: string; new_id?: string; replaced?: string[]; subject?: string };
type ConsolidationRun = { ts: string; model?: string; applied?: AppliedAction[]; proposed?: { op: string; note?: string }[]; rejected?: unknown[] };
type FootprintRow = { ts: string; snapshot_bytes: number; active_facts: number; db_bytes: number; doc_chunks: number; total_chunks: number };
export type Consolidation = {
  state?: { last_run_at?: string; last_attempt_at?: string; sessions_since?: number };
  due?: boolean; reason?: string; runs?: ConsolidationRun[];
  pending?: { staged: number; repeated: number; rules: number; facts: number };
  footprint?: FootprintRow[];
};
export type MemoryData = {
  facts: FactItem[];
  types?: string[];
  index?: { bytes: number; limit: number };
  active?: number;
  consolidation?: Consolidation;
};
type Draft = { type: string; subject: string; text: string };
type ChangeResult = {
  ok?: boolean; error?: string; result?: string; preview?: boolean; older_than?: number; action?: string;
  facts?: { fact_id: string; type: string; subject: string }[]; memory?: MemoryData; draft?: Draft; model?: string;
};
type ExperienceItem = {
  exp_id: string; title: string; tier?: string; confidence?: number; uses?: number; successes?: number; task?: string;
};
type AskHit = { source: string; kind: string; title: string; snippet?: string };
type AskReply = { hits: AskHit[]; answer?: { text: string; model: string } | null; warnings?: string[] };

const TYPES = ["decision", "constraint", "gotcha", "reference"];
const TEXT_MAX = 600;
const RULE_MAX = 160;
const SOON_DAYS = 14;
const field = "w-full rounded-md border border-border bg-background px-2 py-1.5 text-xs focus:outline-none focus:ring-1 focus:ring-primary";
const tone = (t: string) => (t === "constraint" ? "primary" : t === "gotcha" ? "warning" : t === "decision" ? "success" : "neutral") as "primary" | "warning" | "success" | "neutral";
const isActive = (f: FactItem) => (f.status || "active") === "active";
const daysUntil = (d?: string | null) => (d ? Math.round((new Date(d + "T00:00:00").getTime() - Date.now()) / 86400000) : null);

/** Add a fact, or edit one (which supersedes it, keeping the old version on disk). Adding can
 *  start from a pasted note: Draft asks the dashboard's answer model for a crux fact to edit. */
function FactForm({ initial, types, busy, onSave, onCancel }: {
  initial?: FactItem; types: string[]; busy: boolean;
  onSave: (v: Draft) => void; onCancel: () => void;
}) {
  const [type, setType] = useState(initial?.type || "constraint");
  const [subject, setSubject] = useState(initial?.subject || "");
  const [text, setText] = useState(initial?.body || "");
  const [drafted, setDrafted] = useState<string | null>(null);
  const draft = useMutation({
    mutationFn: (note: string) => apiPost<ChangeResult>("/api/memory", { action: "draft", text: note }),
    onSuccess: (d) => {
      if (!d.draft) return setDrafted(d.error || "No draft came back.");
      setType(d.draft.type); setSubject(d.draft.subject); setText(d.draft.text);
      setDrafted(`Drafted by ${d.model || "the answer model"}: check it, then save.`);
    },
    onError: () => setDrafted("The dashboard server did not answer."),
  });
  const ok = subject.trim().length >= 3 && text.trim().length >= 10 && text.length <= TEXT_MAX;
  const rule = text.trim().split("\n")[0] || "";
  return (
    <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (ok) onSave({ type, subject, text }); }}>
      <div className="flex flex-wrap gap-2">
        <select aria-label="Fact type" value={type} onChange={(e) => setType(e.target.value)} className={cn(field, "w-auto")}>
          {types.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        <input aria-label="Subject" value={subject} maxLength={80} onChange={(e) => setSubject(e.target.value)}
          placeholder="Short subject, e.g. routes are a public contract" className={cn(field, "min-w-0 flex-1")} />
      </div>
      <textarea aria-label="Fact text" value={text} rows={initial ? 5 : 4} onChange={(e) => setText(e.target.value)}
        placeholder={"The rule, on one line.\n**Why:** the reason.\n**How to apply:** when it bites.\n\nOr paste a note and press Draft."} className={field} />
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn("text-[11px] text-muted-foreground", (text.length > TEXT_MAX || rule.length > RULE_MAX) && "text-warning")} data-figure-exempt>
          rule line {rule.length}/{RULE_MAX} · {text.length}/{TEXT_MAX} characters
        </span>
        {drafted ? <span className="text-[11px] text-muted-foreground" data-figure-exempt>{drafted}</span> : null}
        <span className="ml-auto" />
        {!initial ? (
          <Button type="button" size="sm" variant="outline" disabled={draft.isPending || text.trim().length < 10}
            title="Turn the text above into a fact with the dashboard's answer model; nothing is saved until you press Remember"
            onClick={() => draft.mutate(text)}>
            <Sparkles size={12} aria-hidden /> {draft.isPending ? "Drafting…" : "Draft"}
          </Button>
        ) : null}
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}><X size={12} aria-hidden /> Cancel</Button>
        <Button type="submit" size="sm" disabled={!ok || busy}><Check size={12} aria-hidden /> {initial ? "Save new version" : "Remember"}</Button>
      </div>
    </form>
  );
}

/** Fact text: `code` spans, **bold** labels (Why, How to apply) and [[id]] links to other facts. */
function FactBody({ text, byId, onOpen }: { text: string; byId: Map<string, FactItem>; onOpen: (id: string) => void }) {
  return (
    <div className="space-y-1.5 text-foreground/90" data-figure-exempt>
      {text.split(/\n+/).map((line, i) => (
        <p key={i} className={i === 0 ? "font-medium text-foreground" : undefined}>
          {line.split(/(\*\*[^*]+\*\*|\[\[[\w.-]+\]\])/g).map((part, j) => {
            if (part.startsWith("**") && part.endsWith("**")) return <strong key={j}>{part.slice(2, -2)}</strong>;
            const link = part.match(/^\[\[([\w.-]+)\]\]$/);
            if (link) {
              const target = byId.get(link[1]);
              return target
                ? <button key={j} type="button" className="text-primary underline-offset-2 hover:underline" onClick={() => onOpen(link[1])}>{target.subject}</button>
                : <span key={j} className="text-muted-foreground line-through" title="no fact with this id">{link[1]}</span>;
            }
            return <InlineCode key={j} text={part} />;
          })}
        </p>
      ))}
    </div>
  );
}

/** Injections per week, oldest first: a decoration beside the measured total, so aria-hidden. */
function Sparkline({ values }: { values: number[] }) {
  const max = Math.max(1, ...values);
  return (
    <svg viewBox={`0 0 ${values.length * 6} 20`} className="h-5 w-24" aria-hidden>
      {values.map((v, i) => (
        <rect key={i} x={i * 6} y={20 - Math.max(v ? 2 : 0.5, (v / max) * 20)} width={4} height={Math.max(v ? 2 : 0.5, (v / max) * 20)}
          className={v ? "fill-primary" : "fill-muted"} />
      ))}
    </svg>
  );
}

/** The versions of a fact: what it replaced (by supersedes or a consolidation merge) and what replaced it. */
function history(f: FactItem, facts: FactItem[], byId: Map<string, FactItem>): FactItem[] {
  const chain: FactItem[] = [];
  const seen = new Set([f.fact_id]);
  const older = (x: FactItem) => [x.supersedes, ...(x.merges || "").split(/[,\s]+/)].filter((id): id is string => !!id);
  const walk = (x: FactItem) => {
    for (const id of older(x)) {
      const o = byId.get(id);
      if (o && !seen.has(id)) { seen.add(id); chain.push(o); walk(o); }
    }
  };
  walk(f);
  for (const n of facts) if (!seen.has(n.fact_id) && older(n).includes(f.fact_id)) { seen.add(n.fact_id); chain.unshift(n); }
  return chain;
}

function FactDetail({ f, facts, byId, types, busy, onChange, onOpen }: {
  f: FactItem; facts: FactItem[]; byId: Map<string, FactItem>; types: string[]; busy: boolean;
  onChange: (body: Record<string, unknown>) => void; onOpen: (id: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const team = f.scope === "team";
  const active = isActive(f);
  const until = daysUntil(f.expires);
  const versions = history(f, facts, byId);
  const linkedFrom = facts.filter((o) => o.fact_id !== f.fact_id && (o.body || "").includes(`[[${f.fact_id}]]`));
  const weekly = f.injections_weekly ?? [];
  if (editing) {
    return (
      <Card className="p-4">
        <FactForm initial={f} types={types} busy={busy} onCancel={() => setEditing(false)}
          onSave={(v) => { onChange({ action: "edit", id: f.fact_id, ...v }); setEditing(false); }} />
      </Card>
    );
  }
  return (
    <Card className="space-y-4 p-4 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={tone(f.type)}>{f.type}</Badge>
        <h2 className="text-sm font-semibold text-foreground">{f.subject}</h2>
        {!active ? <Badge tone={f.status === "expired" ? "warning" : "neutral"}>{f.status}</Badge> : null}
        {team ? <Badge tone="accent">team</Badge> : null}
        {f.confidence ? <Badge>{f.confidence}</Badge> : null}
        <span className="ml-auto flex items-center gap-1">
          {!team && active ? (
            <>
              <Button size="sm" variant="ghost" aria-label={`Edit ${f.subject}`} onClick={() => { setEditing(true); setConfirm(false); }}>
                <Pencil size={12} aria-hidden /> Edit
              </Button>
              <Button size="sm" variant="ghost" aria-label={`Extend ${f.subject}`} disabled={busy}
                title="Keep this fact 90 more days from today" onClick={() => onChange({ action: "extend", id: f.fact_id, days: 90 })}>
                <CalendarPlus size={12} aria-hidden /> Extend
              </Button>
              {confirm ? (
                <Button size="sm" variant="danger" disabled={busy} onClick={() => onChange({ action: "forget", id: f.fact_id })}>Forget?</Button>
              ) : (
                <Button size="sm" variant="ghost" aria-label={`Forget ${f.subject}`} onClick={() => setConfirm(true)}>
                  <Trash2 size={12} aria-hidden />
                </Button>
              )}
            </>
          ) : null}
          {!team && !active ? (
            <Button size="sm" variant="outline" aria-label={`Restore ${f.subject}`} disabled={busy}
              onClick={() => onChange({ action: "restore", id: f.fact_id })}>
              <RotateCcw size={12} aria-hidden /> Restore
            </Button>
          ) : null}
        </span>
      </div>

      {f.body ? <FactBody text={f.body} byId={byId} onOpen={onOpen} /> : null}

      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-4">
        <div><dt className="text-[10px] uppercase text-muted-foreground">Injected</dt>
          <dd className="flex items-center gap-2"><Num p="measured">{f.injections_count ?? 0}</Num>{weekly.length ? <Sparkline values={weekly} /> : null}</dd></div>
        <div><dt className="text-[10px] uppercase text-muted-foreground" title="Sessions where the digest carried this fact and a file it names was touched">Hits</dt>
          <dd><Num p="measured">{f.hits ?? 0}</Num>{f.last_hit ? <span className="ml-1 font-mono text-muted-foreground">last {f.last_hit}</span> : null}</dd></div>
        <div><dt className="text-[10px] uppercase text-muted-foreground">Created</dt><dd className="font-mono">{f.created || "—"}</dd></div>
        <div><dt className="text-[10px] uppercase text-muted-foreground">Expires</dt>
          <dd className={cn("font-mono", until !== null && until <= SOON_DAYS && "text-warning")}>{f.expires || "never"}</dd></div>
        {f.addresses ? <div><dt className="text-[10px] uppercase text-muted-foreground">Addresses</dt><dd className="font-mono">{f.addresses}</dd></div> : null}
        {f.source ? <div><dt className="text-[10px] uppercase text-muted-foreground">Source</dt><dd className="font-mono">{f.source}</dd></div> : null}
        {f.recurrence ? <div><dt className="text-[10px] uppercase text-muted-foreground">Recurrence</dt><dd className="font-mono">{f.recurrence}</dd></div> : null}
        {f.path ? <div className="col-span-2"><dt className="text-[10px] uppercase text-muted-foreground">File</dt><dd className="truncate font-mono" title={f.path}>{f.path}</dd></div> : null}
      </dl>

      {f.files?.length ? (
        <div>
          <div className="mb-1 text-[10px] uppercase text-muted-foreground">Files it names</div>
          <div className="flex flex-wrap gap-1">{f.files.map((p) => <code key={p} className="rounded bg-muted px-1 py-px font-mono text-[10px]">{p}</code>)}</div>
        </div>
      ) : null}

      {linkedFrom.length ? (
        <div>
          <div className="mb-1 text-[10px] uppercase text-muted-foreground">Linked from</div>
          <div className="flex flex-wrap gap-2">{linkedFrom.map((o) => (
            <button key={o.fact_id} type="button" className="text-primary hover:underline" onClick={() => onOpen(o.fact_id)} data-figure-exempt>{o.subject}</button>
          ))}</div>
        </div>
      ) : null}

      {versions.length ? (
        <div>
          <div className="mb-1 flex items-center gap-1 text-[10px] uppercase text-muted-foreground"><History size={11} aria-hidden /> Versions</div>
          <ul className="divide-y divide-border rounded-md border border-border">
            {versions.map((v) => (
              <li key={v.fact_id} className="flex items-center gap-2 px-2.5 py-1.5" data-figure-exempt>
                <Badge tone={isActive(v) ? "success" : "neutral"}>{v.status || "active"}</Badge>
                <button type="button" className="min-w-0 flex-1 truncate text-left hover:underline" onClick={() => onOpen(v.fact_id)}>{(v.body || v.subject).split("\n")[0]}</button>
                <span className="font-mono text-[10px] text-muted-foreground">{v.created}</span>
                {!isActive(v) && v.scope !== "team" ? (
                  <Button size="sm" variant="ghost" aria-label={`Restore version ${v.fact_id}`} disabled={busy}
                    onClick={() => onChange({ action: "restore", id: v.fact_id })}><RotateCcw size={12} aria-hidden /></Button>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {team ? <p className="text-[11px] text-muted-foreground">Synced by merge-team; edit it at its source.</p> : null}
    </Card>
  );
}

/** LL-015: the background consolidation — when it last ran, what it changed (each change undoable),
 *  what waits for it, and how big memory and the database are over time. */
function ConsolidationCard({ c, busy, onChange }: { c: Consolidation; busy: boolean; onChange: (body: Record<string, unknown>) => void }) {
  const run = c.runs?.[0];
  const fp = c.footprint ?? [];
  const last = fp[fp.length - 1];
  const p = c.pending;
  return (
    <Card>
      <CardHeader title="Consolidation" subtitle={<span data-figure-exempt>Runs in the background after sessions and past 70 facts: merges duplicates, retires stale facts, keeps the newer side of a conflict. Every change can be undone.</span>}
        right={<span className="flex items-center gap-1">
          {c.due ? <Button size="sm" variant="ghost" disabled={busy} onClick={() => onChange({ action: "dismiss" })}>Dismiss</Button> : null}
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onChange({ action: "consolidate" })}><Play size={12} aria-hidden /> Run now</Button>
        </span>} />
      <div className="grid gap-4 px-4 pb-4 text-xs md:grid-cols-[1fr_1fr]">
        <div className="space-y-2">
          <div className="text-muted-foreground" data-figure-exempt>
            {c.state?.last_run_at ? <>Last run <time className="font-mono">{c.state.last_run_at.replace("T", " ")}</time>{run?.model ? ` by ${run.model}` : ""}</> : "Never run yet."}
            {c.due ? <span className="ml-1 text-warning">· due: {c.reason}</span> : null}
          </div>
          {p ? (
            <div className="flex flex-wrap gap-3 text-muted-foreground">
              <span><Num p="measured">{p.staged}</Num> staged</span>
              <span><Num p="measured">{p.repeated}</Num> repeated</span>
              <span><Num p="measured">{p.facts}</Num> proposed {pl(p.facts, "fact")}</span>
              <span><Num p="measured">{p.rules}</Num> proposed {pl(p.rules, "rule")}</span>
            </div>
          ) : null}
          {run?.applied?.length ? (
            <ul className="divide-y divide-border rounded-md border border-border">
              {run.applied.map((a) => (
                <li key={a.new_id} className="flex items-center gap-2 px-2.5 py-1.5" data-figure-exempt>
                  <Badge tone="primary">{a.op}</Badge>
                  <span className="min-w-0 flex-1 truncate">{a.subject}</span>
                  <span className="text-[10px] text-muted-foreground">replaced {a.replaced?.length ?? 0}</span>
                  {a.new_id ? (
                    <Button size="sm" variant="ghost" aria-label={`Undo ${a.subject}`} disabled={busy}
                      onClick={() => onChange({ action: "undo", id: a.new_id })}><Undo2 size={12} aria-hidden /> Undo</Button>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : <p className="text-muted-foreground">The last run changed nothing.</p>}
          {run?.proposed?.length ? <p className="text-muted-foreground"><Num p="measured">{run.proposed.length}</Num> {pl(run.proposed.length, "change")} sent to Inbox › Proposals for you to decide.</p> : null}
        </div>
        <div>
          <div className="mb-1 text-[10px] uppercase text-muted-foreground">Footprint</div>
          {last ? (
            <>
              <div className="flex flex-wrap gap-3">
                <span><Num p="measured">{last.active_facts}</Num> active facts</span>
                <span><Num p="measured">{(last.db_bytes / 1048576).toFixed(1)}</Num> MB database</span>
                <span><Num p="measured">{(last.snapshot_bytes / 1024).toFixed(1)}</Num> KB snapshot</span>
                <span><Num p="measured">{last.doc_chunks}</Num> doc chunks</span>
              </div>
              {fp.length > 1 ? (
                <div className="mt-2 h-24" aria-hidden>
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={fp.map((r) => ({ day: r.ts.slice(5, 10), facts: r.active_facts, mb: +(r.db_bytes / 1048576).toFixed(1) }))}>
                      <XAxis dataKey="day" tick={{ fontSize: 9, fill: "hsl(var(--muted-foreground))" }} tickLine={false} axisLine={false} />
                      <YAxis yAxisId="f" hide /><YAxis yAxisId="m" hide orientation="right" />
                      <Tooltip contentStyle={{ fontSize: 11 }} />
                      <Line yAxisId="f" type="monotone" dataKey="facts" name="active facts" stroke="hsl(var(--primary))" dot={false} strokeWidth={1.5} />
                      <Line yAxisId="m" type="monotone" dataKey="mb" name="database MB" stroke="hsl(var(--muted-foreground))" dot={false} strokeWidth={1.5} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              ) : <p className="mt-1 text-[11px] text-muted-foreground">One day recorded; the trend appears from tomorrow.</p>}
            </>
          ) : <p className="text-muted-foreground">No footprint recorded yet; `agent-spec-platform.py compact` writes one a day.</p>}
        </div>
      </div>
    </Card>
  );
}

/** LL-014: a question answered from memory only, each fact it rests on one click away. */
function AskMemory({ facts, onOpen }: { facts: FactItem[]; onOpen: (id: string) => void }) {
  const [q, setQ] = useState("");
  const ask = useMutation({ mutationFn: (text: string) => apiGet<AskReply>(`/api/ask?kind=memory&limit=6&q=${encodeURIComponent(text)}`) });
  const match = (source: string) => facts.find((f) => source.endsWith(`/${f.fact_id}.md`) || f.path === source);
  return (
    <Card className="p-4 text-xs">
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (q.trim()) ask.mutate(q.trim()); }}>
        <label className="relative flex-1">
          <MessageSquare size={12} className="absolute left-2 top-2 text-muted-foreground" aria-hidden />
          <input aria-label="Ask memory" value={q} onChange={(e) => setQ(e.target.value)}
            placeholder="Ask memory, e.g. what do we know about the WSL clock?" className={cn(field, "pl-6")} />
        </label>
        <Button type="submit" size="sm" disabled={ask.isPending || !q.trim()}>{ask.isPending ? "Asking…" : "Ask"}</Button>
      </form>
      {ask.isError ? <p className="mt-2 text-danger">The dashboard server did not answer.</p> : null}
      {ask.data ? (
        <div className="mt-3 space-y-2">
          {ask.data.answer ? (
            <div className="rounded-md bg-muted/50 p-2.5" data-figure-exempt>
              <InlineCode text={ask.data.answer.text} />
              <div className="mt-1 text-[10px] text-muted-foreground">answered by {ask.data.answer.model} from the facts below</div>
            </div>
          ) : null}
          {ask.data.hits.length ? (
            <ol className="space-y-1">
              {ask.data.hits.map((h, i) => {
                const f = match(h.source);
                return (
                  <li key={h.source + i} className="flex gap-2" data-figure-exempt>
                    <span className="font-mono text-muted-foreground">[{i + 1}]</span>
                    {f ? <button type="button" className="text-left text-primary hover:underline" onClick={() => onOpen(f.fact_id)}>{f.subject}</button>
                      : <span className="font-mono">{h.title || h.source}</span>}
                  </li>
                );
              })}
            </ol>
          ) : <p className="text-muted-foreground">No fact matches. Index memory with `agent-spec-platform.py ingest index` if facts are new.</p>}
        </div>
      ) : null}
    </Card>
  );
}

/** Memory: a list of facts grouped by type (plus expiring and retired), the chosen fact in full beside it. */
function MemoryPanel() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["memory"], queryFn: () => apiGet<MemoryData>("/api/memory"), refetchInterval: 30000 });
  const [scope, setScope] = useState<"all" | "local" | "team">("all");
  const [type, setType] = useState("all");
  const [text, setText] = useState("");
  const [retired, setRetired] = useState(false);
  const [adding, setAdding] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [days, setDays] = useState(90);
  const [preview, setPreview] = useState<ChangeResult | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const change = useMutation({
    mutationFn: (body: Record<string, unknown>) => apiPost<ChangeResult>("/api/memory", body),
    onSuccess: (data, body) => {
      if (data.memory) qc.setQueryData(["memory"], data.memory);
      else void qc.invalidateQueries({ queryKey: ["memory"] });
      if (data.error) return setMessage({ ok: false, text: data.error });
      if (data.preview) return setPreview(data);
      setMessage({ ok: true, text: data.result || "done" });
      setAdding(false);
      if (body.action === "prune") setPreview(null);
    },
    onError: () => setMessage({ ok: false, text: "The dashboard server did not answer." }),
  });

  const d = q.data;
  const types = d?.types?.length ? d.types : TYPES;
  const all = useMemo(() => d?.facts ?? [], [d]);
  const byId = useMemo(() => new Map(all.map((f) => [f.fact_id, f])), [all]);
  const shown = useMemo(() => {
    const needle = text.trim().toLowerCase();
    return all.filter((f) =>
      (scope === "all" || (f.scope || "local") === scope)
      && (type === "all" || f.type === type)
      && (retired || isActive(f))
      && (!needle || `${f.subject} ${f.body ?? ""}`.toLowerCase().includes(needle)));
  }, [all, scope, type, text, retired]);
  const groups = useMemo(() => {
    const soon = shown.filter((f) => isActive(f) && (daysUntil(f.expires) ?? Infinity) <= SOON_DAYS);
    const out: [string, FactItem[]][] = [];
    if (soon.length) out.push(["Expiring soon", soon]);
    for (const t of types) {
      const items = shown.filter((f) => isActive(f) && f.type === t && !soon.includes(f));
      if (items.length) out.push([t, items]);
    }
    const old = shown.filter((f) => !isActive(f));
    if (old.length) out.push(["Retired", old]);
    return out;
  }, [shown, types]);

  if (!d) return q.isError ? <p className="p-6 text-xs text-danger">Could not load memory.</p> : <PageSkeleton label="Loading memory" />;
  const current = (selected && byId.get(selected)) || groups[0]?.[1][0];
  const over = d.index ? d.index.bytes > d.index.limit : false;
  const pct = d.index ? Math.min(100, Math.round((d.index.bytes / d.index.limit) * 100)) : 0;
  const retiredCount = all.filter((f) => !isActive(f)).length;
  const open = (id: string) => {
    const f = byId.get(id);
    if (f && !isActive(f)) setRetired(true);
    setSelected(id); setAdding(false);
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <Card className="px-4 py-3">
          <div className="text-[11px] uppercase tracking-wide text-muted-foreground">Active facts</div>
          <div className="metric mt-1 text-xl font-semibold"><Num p="measured">{d.active ?? all.length}</Num></div>
          <div className="text-[11px] text-muted-foreground"><Num p="measured">{retiredCount}</Num> retired, kept on disk</div>
        </Card>
        <Card className="px-4 py-3">
          <div className="text-[11px] uppercase tracking-wide text-muted-foreground">Memory index</div>
          <div className={cn("metric mt-1 text-xl font-semibold", over && "text-warning")}>
            <Num p="measured">{(d.index?.bytes ?? 0).toLocaleString("en-US")}</Num> <span className="text-xs font-normal text-muted-foreground">/ <Num p="measured">{(d.index?.limit ?? 0).toLocaleString("en-US")}</Num> B</span>
          </div>
          <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted" role="meter" aria-label="Memory index size"
            aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
            <div className={cn("h-full rounded-full", over ? "bg-warning" : "bg-success")} style={{ width: `${pct}%` }} />
          </div>
        </Card>
        <Card className="px-4 py-3">
          <div className="text-[11px] uppercase tracking-wide text-muted-foreground">Injected into chats</div>
          <div className="metric mt-1 text-xl font-semibold">
            <Num p="measured">{all.reduce((n, f) => n + (f.injections_count ?? 0), 0)}</Num>
          </div>
          <div className="text-[11px] text-muted-foreground">
            times the session-start digest carried a fact · <Num p="measured">{all.filter(isActive).reduce((n, f) => n + (f.hits ?? 0), 0)}</Num> hits on active facts
          </div>
        </Card>
      </div>

      {d.consolidation ? <ConsolidationCard c={d.consolidation} busy={change.isPending} onChange={(b) => change.mutate(b)} /> : null}

      <AskMemory facts={all} onOpen={open} />

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <label className="relative">
          <Search size={12} className="absolute left-2 top-2 text-muted-foreground" aria-hidden />
          <input aria-label="Search facts" value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter facts"
            className={cn(field, "w-56 pl-6")} />
        </label>
        <select aria-label="Filter by type" value={type} onChange={(e) => setType(e.target.value)} className={cn(field, "w-auto")}>
          <option value="all">all types</option>
          {types.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        {(["all", "local", "team"] as const).map((sc) => (
          <button key={sc} type="button" onClick={() => setScope(sc)}
            className={cn("rounded-md px-2.5 py-1 text-[11px] font-medium uppercase transition-colors",
              scope === sc ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground hover:text-foreground")}>
            {sc}
          </button>
        ))}
        <label className="flex items-center gap-1 text-muted-foreground">
          <input type="checkbox" checked={retired} onChange={(e) => setRetired(e.target.checked)} /> show retired
        </label>
        <span className="ml-auto text-muted-foreground">Showing <Num p="measured">{shown.length}</Num> {pl(shown.length, "fact")}</span>
        <Button size="sm" onClick={() => setAdding(true)}><Plus size={12} aria-hidden /> Add fact</Button>
      </div>

      {message ? (
        <p role="status" className={cn("text-xs", message.ok ? "text-success" : "text-danger")} data-figure-exempt>{message.text}</p>
      ) : null}

      {adding ? (
        <Card className="p-4">
          <FactForm types={types} busy={change.isPending} onCancel={() => setAdding(false)}
            onSave={(v) => change.mutate({ action: "add", ...v })} />
        </Card>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Card className="max-h-[70vh] overflow-auto text-xs">
          {groups.length === 0 ? (
            <Empty title="No facts match" hint="Facts come from /agent-spec-remember, approved proposals, or Add fact above." />
          ) : groups.map(([name, items]) => (
            <div key={name}>
              <div className="sticky top-0 z-10 flex items-center gap-2 border-b border-border bg-card px-3 py-1.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                <span data-figure-exempt>{name}</span><span className="ml-auto"><Num p="measured">{items.length}</Num></span>
              </div>
              {items.map((f) => (
                <button key={f.fact_id} type="button" onClick={() => setSelected(f.fact_id)}
                  className={cn("block w-full border-b border-border px-3 py-2 text-left transition-colors hover:bg-muted/60",
                    current?.fact_id === f.fact_id && "bg-primary/5", !isActive(f) && "opacity-60")}>
                  <div className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate font-medium text-foreground" data-figure-exempt>{f.subject}</span>
                    {f.scope === "team" ? <Badge tone="accent">team</Badge> : null}
                    {!isActive(f) ? <Badge>{f.status}</Badge> : null}
                    <span className="font-mono text-[10px] text-muted-foreground" title="injections · hits">{f.injections_count ?? 0}·{f.hits ?? 0}</span>
                  </div>
                  {f.body ? <div className="truncate text-muted-foreground" data-figure-exempt><InlineCode text={f.body.split("\n")[0]} /></div> : null}
                </button>
              ))}
            </div>
          ))}
        </Card>
        {current ? (
          <FactDetail key={current.fact_id} f={current} facts={all} byId={byId} types={types} busy={change.isPending}
            onChange={(b) => change.mutate(b)} onOpen={open} />
        ) : <Card className="p-6 text-xs text-muted-foreground">Pick a fact to see it in full.</Card>}
      </div>

      <Card>
        <CardHeader title="Prune old facts" subtitle="Preview first. Constraints are never pruned by age; pruned facts move to memory/archived/ and can be restored."
          right={<Scissors size={14} className="text-muted-foreground" aria-hidden />} />
        <div className="flex flex-wrap items-center gap-2 px-4 pb-3 text-xs">
          <label className="flex items-center gap-2">Older than
            <input type="number" min={1} max={3650} value={days} aria-label="Days"
              onChange={(e) => { setDays(Number(e.target.value)); setPreview(null); }} className={cn(field, "w-20")} />
            days
          </label>
          <Button size="sm" variant="outline" disabled={change.isPending}
            onClick={() => change.mutate({ action: "prune", older_than: days })}>Preview</Button>
          {preview?.facts ? (
            preview.facts.length ? (
              <Button size="sm" variant="danger" disabled={change.isPending}
                onClick={() => change.mutate({ action: "prune", older_than: preview.older_than, apply: true })}>
                <Trash2 size={12} aria-hidden /><span>Archive <Num p="measured">{preview.facts.length}</Num> {pl(preview.facts.length, "fact")}</span>
              </Button>
            ) : <span className="text-muted-foreground">Nothing that old.</span>
          ) : null}
        </div>
        {preview?.facts?.length ? (
          <ul className="max-h-48 overflow-auto border-t border-border text-xs">
            {preview.facts.map((f) => (
              <li key={f.fact_id} className="flex gap-2 px-4 py-1" data-figure-exempt>
                <Badge>{f.type}</Badge><span className="truncate">{f.subject}</span>
              </li>
            ))}
          </ul>
        ) : null}
      </Card>
    </div>
  );
}

export function Knowledge() {
  const [tab, setTab] = useState<"memory" | "flywheel">("memory");
  const memory = useQuery({ queryKey: ["memory"], queryFn: () => apiGet<MemoryData>("/api/memory"), refetchInterval: 30000 });
  const exp = useQuery({ queryKey: ["experiences"], queryFn: () => apiGet<{ experiences: ExperienceItem[] }>("/api/experiences") });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-foreground">Memory</h1>
        <p className="text-xs text-muted-foreground">
          Durable project facts read back at every session start, and the experiences the learning loop reuses
        </p>
      </div>

      <div className="flex gap-2 border-b border-border text-xs">
        {([
          ["memory", "Facts", memory.data?.active ?? memory.data?.facts?.length ?? 0],
          ["flywheel", "Experiences", exp.data?.experiences?.length ?? 0],
        ] as const).map(([t, label, count]) => (
          <button key={t} type="button" onClick={() => setTab(t)}
            className={cn("border-b-2 pb-2.5 font-medium transition-colors",
              tab === t ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground")}>
            <span data-figure-exempt>{label}</span> (<Num p="measured">{count}</Num>)
          </button>
        ))}
      </div>

      {tab === "memory" && <MemoryPanel />}

      {tab === "flywheel" && (
        <div className="space-y-4">
          <Card className="p-4 text-xs text-muted-foreground">
            The learning flywheel promotes candidate corrections into trusted experiences and proposed skills.
            Promote or deprecate them in Inbox › Proposals.
          </Card>
          <Card className="divide-y divide-border text-xs">
            {(exp.data?.experiences ?? []).length === 0 ? (
              <div className="p-6 text-center text-muted-foreground">No flywheel experiences recorded yet.</div>
            ) : (
              (exp.data?.experiences ?? []).map((e) => (
                <div key={e.exp_id} className="space-y-1 p-3.5 hover:bg-muted/60">
                  <div className="flex items-start justify-between gap-3">
                    {/* The title is the task's first line cut short: show the task once, clamped. */}
                    <span className="line-clamp-2 font-medium text-foreground" title={e.task || e.title} data-figure-exempt>{e.task && e.task.startsWith((e.title || "").trim()) ? e.task : e.title}</span>
                    <Badge tone={(e.tier || "trusted") === "trusted" ? "success" : "neutral"} className="shrink-0">{e.tier || "trusted"}</Badge>
                  </div>
                  {e.task && !e.task.startsWith((e.title || "").trim()) ? <p className="line-clamp-2 text-muted-foreground" data-figure-exempt>{e.task}</p> : null}
                  <div className="flex items-center gap-3 pt-1 font-mono text-[10px] text-muted-foreground">
                    <span>Uses: <Num p="measured">{e.uses ?? 0}</Num></span>
                    <span>Successes: <Num p="measured">{e.successes ?? 0}</Num></span>
                  </div>
                </div>
              ))
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
