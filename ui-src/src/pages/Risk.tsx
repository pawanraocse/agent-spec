import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Lock, Plus, ShieldAlert, X } from "lucide-react";
import { apiGet, apiPost } from "../api/client";
import { Num, Stat } from "../components/Num";
import { Badge } from "../components/ui/badge";
import { Card, CardHeader, Empty } from "../components/ui/card";
import { cn, relTime } from "../lib/utils";
import { PageSkeleton } from "../components/ui/skeleton";

type Pending = {
  key: string; tool: string; target: string; file?: string; tier: number; reasons: string[];
  fan_in?: number; cross_repo_callers?: number; session?: string | null; first_blocked: string; attempts: number;
};
type Event = { ts: string; event: string; key?: string; tier?: number; tool?: string; target?: string; by?: string; session?: string | null; reasons?: string[]; error?: string };
export type Toggles = {
  block_destructive: boolean; block_fan_in: boolean; block_cross_repo: boolean; block_migrations: boolean; block_core_layers: boolean;
};
export type RiskData = {
  enabled: boolean;
  config: ({ enforce: string; tier2_fan_in: number; tier3_fan_in: number; approval_ttl_s: number; gated_files: string[] } & Toggles) | null;
  pending: Pending[]; counts: Record<"blocked" | "warned" | "approved" | "denied" | "used" | "error", number>;
  tiers: { "2": number; "3": number }; sessions: { session: string; tier2: number; tier3: number }[];
  recent: Event[]; log: string;
};

const TONE: Record<string, "success" | "danger" | "warning" | "primary" | "neutral"> = {
  blocked: "danger", warned: "warning", approved: "success", used: "primary", denied: "neutral", error: "danger",
};

/** Each rule the user can turn on. Off by default: only the gate's own files block until a rule is on. */
const RULES: { key: keyof Toggles; label: string; what: string }[] = [
  { key: "block_destructive", label: "Destructive shell commands",
    what: "rm -rf of source, git push --force, git reset --hard, git clean -f, kubectl delete, terraform apply, DROP TABLE. Build output (target/, node_modules/, dist/) is exempt." },
  { key: "block_fan_in", label: "Files many others depend on",
    what: "Edits to a file with at least the tier-3 dependent count from the code graph (see Gate mode)." },
  { key: "block_cross_repo", label: "Files other repos call",
    what: "Edits to a file that a service in another repo calls (mesh graph)." },
  { key: "block_migrations", label: "Database migrations",
    what: "*migrations/*, *migrate/*, *.migration.*, alembic versions, flyway SQL." },
  { key: "block_core_layers", label: "Core layers",
    what: "Files in the layers listed as core_layers in risk.json (domain and core by default)." },
];

/** Choose what blocks: rule switches and a list of specific files or globs that always wait for approval. */
function BlockRules({ d }: { d: RiskData }) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState("");
  const save = useMutation({
    mutationFn: (set: Record<string, unknown>) => apiPost<{ ok?: boolean; risk?: RiskData; error?: string }>("/api/risk/settings", { set }),
    onSuccess: (data) => { if (data.risk) qc.setQueryData(["risk"], data.risk); },
  });
  const cfg = d.config;
  const files = cfg?.gated_files ?? [];
  return (
    <Card>
      <CardHeader title="What gets blocked"
        subtitle={<>Only the gate&apos;s own code (<code>.agent-spec/bin</code>) blocks by default. Turn a rule on to make it wait for approval; anything off is still recorded.</>} />
      <ul className="divide-y divide-border">
        <li className="flex items-start gap-3 px-4 py-3">
          <Lock size={14} className="mt-0.5 shrink-0 text-muted-foreground" aria-hidden />
          <div className="min-w-0 flex-1">
            <div className="text-sm font-medium">Gate code and state <Badge tone="danger">always</Badge></div>
            <p className="text-xs text-muted-foreground"><code>.agent-spec/bin/*</code>, <code>.agent-spec/risk.json</code>, <code>.agent-spec/risk/*</code>, <code>.cursor/hooks*</code>. The agent can never approve a change to these.</p>
          </div>
        </li>
        {RULES.map((r) => {
          const on = Boolean(cfg?.[r.key]);
          return (
            <li key={r.key} className="flex items-start gap-3 px-4 py-3">
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium">{r.label}</div>
                <p className="text-xs text-muted-foreground" data-figure-exempt>{r.what}</p>
              </div>
              <button type="button" role="switch" aria-checked={on} aria-label={r.label} disabled={save.isPending || !cfg}
                onClick={() => save.mutate({ [r.key]: !on })}
                className={cn("relative mt-0.5 inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors disabled:opacity-50",
                  on ? "border-danger bg-danger/80" : "border-border bg-muted")}>
                <span className={cn("inline-block h-3.5 w-3.5 rounded-full bg-background transition-transform", on ? "translate-x-4" : "translate-x-0.5")} />
              </button>
            </li>
          );
        })}
        <li className="px-4 py-3">
          <div className="text-sm font-medium">Specific files <span className="text-xs font-normal text-muted-foreground">(always wait for approval)</span></div>
          <p className="text-xs text-muted-foreground">Paths relative to the project; globs allowed, e.g. <code>src/api/*.ts</code>.</p>
          {files.length ? (
            <div className="mt-2 flex flex-wrap gap-2">
              {files.map((f) => (
                <span key={f} className="inline-flex items-center gap-1 rounded-md border border-border bg-muted/40 px-2 py-0.5 font-mono text-xs">
                  {f}
                  <button type="button" aria-label={`Remove ${f} from the gate`} disabled={save.isPending}
                    onClick={() => save.mutate({ gated_files: files.filter((x) => x !== f) })}
                    className="text-muted-foreground hover:text-danger disabled:opacity-50">
                    <X size={11} aria-hidden />
                  </button>
                </span>
              ))}
            </div>
          ) : null}
          <form className="mt-2 flex gap-2" onSubmit={(e) => {
            e.preventDefault();
            const pattern = draft.trim();
            if (pattern) save.mutate({ gated_files: [...files, pattern] }, { onSuccess: () => setDraft("") });
          }}>
            <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="src/api/*.ts" aria-label="File or glob to gate"
              className="h-8 min-w-0 flex-1 rounded-md border border-border bg-background px-2 font-mono text-xs" />
            <button type="submit" disabled={!draft.trim() || save.isPending}
              className="inline-flex h-8 items-center gap-1 rounded-md bg-primary px-3 text-xs text-primary-foreground disabled:opacity-50">
              <Plus size={12} aria-hidden />Add
            </button>
          </form>
        </li>
      </ul>
      {save.error ? <p className="border-t border-border px-4 py-2 text-xs text-danger">{(save.error as Error).message}</p> : null}
    </Card>
  );
}

/** H-030 / P4-016: a tier-3 change the preToolUse gate blocked waits here with its blast radius.
 *  Approve lets the agent's next identical call through once; every decision is in risk.jsonl. */
export function Risk() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["risk"], queryFn: () => apiGet<RiskData>("/api/risk"), refetchInterval: 5000 });
  const decide = useMutation({
    mutationFn: (v: { key: string; decision: "approve" | "deny" }) => apiPost<{ ok?: boolean; error?: string; risk?: RiskData }>("/api/risk", v),
    onSuccess: (data) => { if (data.risk) qc.setQueryData(["risk"], data.risk); },
  });
  const d = q.data;
  if (!d) return q.isError ? <p className="p-6 text-xs text-danger">Could not load the risk panel.</p> : <PageSkeleton label="Loading the risk panel" />;
  if (!d.enabled) return <Empty title="Risk gate not installed" hint="Re-run ./install.sh --register for this project to add agent-spec-risk.py." />;
  const c = d.counts;
  const ttlMin = Math.round((d.config?.approval_ttl_s ?? 1800) / 60);
  return (
    <div className="space-y-5 p-6">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Waiting for you" value={d.pending.length} p="measured" hint={<span data-figure-exempt>tier-3 actions blocked</span>} />
        <Stat label="Blocked" value={c.blocked} p="measured" hint={<><Num p="measured">{c.approved}</Num> approved · <Num p="measured">{c.denied}</Num> denied</>} />
        <Stat label="Warned" value={c.warned} p="measured" hint={<span data-figure-exempt>tier 2: allowed, recorded</span>} />
        <Stat label="Gate mode" value={d.config?.enforce ?? "—"} p="measured"
          hint={d.config ? <><span data-figure-exempt>tier 2 at</span> <Num p="measured">{d.config.tier2_fan_in}</Num><span data-figure-exempt>, tier 3 at</span> <Num p="measured">{d.config.tier3_fan_in}</Num> dependents</> : undefined} />
      </div>

      <BlockRules d={d} />

      <Card>
        <CardHeader title="Waiting for approval"
          subtitle={<>An approval lets the same change through once, within <Num p="measured">{ttlMin}</Num> minutes. Thresholds: <code>.agent-spec/risk.json</code>.</>}
          right={<ShieldAlert size={14} className="text-muted-foreground" aria-hidden />} />
        {d.pending.length === 0 ? (
          <Empty title="Nothing is waiting" hint="When the agent tries a change many files depend on, it stops here until you decide." />
        ) : (
          <ul className="divide-y divide-border">
            {d.pending.map((p) => (
              <li key={p.key} className="flex flex-wrap items-start gap-3 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="danger"><span data-figure-exempt>tier {p.tier}</span></Badge>
                    <span className="font-mono text-sm">{p.file || p.target}</span>
                    <span className="text-xs text-muted-foreground">{p.tool}</span>
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground" data-figure-exempt>{p.reasons.join(" · ")}</p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    blocked <time dateTime={p.first_blocked}>{relTime(p.first_blocked)}</time> · <Num p="measured">{p.attempts}</Num> attempt(s)
                    {p.fan_in != null ? <> · <Num p="measured">{p.fan_in}</Num> direct dependents</> : null}
                    {p.cross_repo_callers ? <> · <Num p="measured">{p.cross_repo_callers}</Num> cross-repo callers</> : null}
                  </p>
                </div>
                <div className="flex gap-2">
                  <button type="button" disabled={decide.isPending} onClick={() => decide.mutate({ key: p.key, decision: "approve" })}
                    className="inline-flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-xs text-primary-foreground disabled:opacity-50">
                    <Check size={12} aria-hidden /> Approve once
                  </button>
                  <button type="button" disabled={decide.isPending} onClick={() => decide.mutate({ key: p.key, decision: "deny" })}
                    className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-muted disabled:opacity-50">
                    <X size={12} aria-hidden /> Deny
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
        {decide.data?.error ? <p className="border-t border-border px-4 py-2 text-xs text-danger">{decide.data.error}</p> : null}
      </Card>

      {d.sessions.length ? (
        <Card>
          <CardHeader title="Risky chats" subtitle={<span data-figure-exempt>Tier-2 warnings and tier-3 blocks per conversation, most tier-3 first.</span>} />
          <table className="w-full text-xs">
            <thead className="text-left text-muted-foreground">
              <tr><th className="px-4 py-2 font-medium">Conversation</th><th className="py-2 text-right font-medium">Warned</th><th className="px-4 py-2 text-right font-medium">Blocked</th></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {d.sessions.map((s) => (
                <tr key={s.session}>
                  <td className="px-4 py-1.5 font-mono">{s.session}</td>
                  <td className="py-1.5 text-right"><Num p="measured">{s.tier2}</Num></td>
                  <td className="px-4 py-1.5 text-right"><Num p="measured">{s.tier3}</Num></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      ) : null}

      <Card>
        <CardHeader title="Decision trail" subtitle={<>Newest first, from <code>{d.log}</code>: who decided what, and when it was used.</>} />
        {d.recent.length === 0 ? (
          <Empty title="No risk events yet" hint="Rows appear when the gate warns on or blocks a change." />
        ) : (
          <table className="w-full text-xs">
            <thead className="text-left text-muted-foreground">
              <tr><th className="px-4 py-2 font-medium">When</th><th className="py-2 font-medium">Event</th><th className="py-2 font-medium">Tier</th><th className="py-2 font-medium">Target</th><th className="px-4 py-2 font-medium">By</th></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {d.recent.map((e, i) => (
                <tr key={`${e.ts}-${i}`}>
                  <td className="whitespace-nowrap px-4 py-1.5"><time dateTime={e.ts}>{relTime(e.ts)}</time></td>
                  <td className="py-1.5"><Badge tone={TONE[e.event] ?? "neutral"}>{e.event}</Badge></td>
                  <td className="py-1.5">{e.tier != null ? <Num p="measured">{e.tier}</Num> : "—"}</td>
                  <td className="max-w-md truncate py-1.5 font-mono" title={e.error || e.target}>{e.error || e.target || "—"}</td>
                  <td className="px-4 py-1.5 text-muted-foreground">{e.by || (e.event === "used" ? "agent retry" : "gate")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
