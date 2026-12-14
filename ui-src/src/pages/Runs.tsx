import { Button } from "../components/ui/button";
import { Card } from "../components/ui/card";
import { Num, rowProv } from "../components/Num";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { apiGet, apiPost } from "../api/client";
import { copyText, fmtTokens, pl, relTime } from "../lib/utils";
import { useQuery } from "@tanstack/react-query";
import { Skeleton } from "../components/ui/skeleton";

type RunRow = { request_id: string; status: string; tokens_total: number; workflow_id?: string | null; source?: string; tokens_estimated?: number;
  prompt?: string | null; started?: string | null; step_count?: number };
type Step = {
  step_id: string;
  ordinal: number;
  kind: string;
  name: string;
  status: string;
  duration_ms?: number;
  tokens_input?: number;
  tokens_output?: number;
  tokens_cache_read?: number;
  bytes_in?: number;
  context?: StepContext | null;
  /** H-072: model tier, cost and the steps it waited for. */
  model?: string | null;
  cost_usd?: number;
  needs?: string[];
  /** H-071: the step's write set, where it came from, and the steps it waited behind. */
  writes?: string[];
  writes_from?: string | null;
  waited_for?: { step: string; shared: string[] }[];
  sequential?: boolean;
};
// P4-015: a typed step's context, pruned to its handoff input vs the full pass-through.
type StepContext = { schema?: string; pruned: boolean; passthrough_bytes: number; context_bytes: number; reason?: string | null };
type Subagent = { agent?: string; model?: string; status: string; latency_ms?: number; error?: string };
type RunDetailPayload = {
  run?: Record<string, unknown>;
  steps?: Step[];
  subagents?: Subagent[];
  waterfall?: { name: string; kind: string; ordinal: number; status: string; duration_ms?: number; tokens?: number; model?: string | null; cost_usd?: number }[];
  critical_path?: { steps: string[]; duration_ms: number } | null;
  context?: { steps: number; pruned: number; passthrough_bytes: number; context_bytes: number } | null;
};

/** A step's recorded cost; the run CLI records 0 when the caller passed no --cost-usd. */
function usd(v?: number): string {
  const n = v ?? 0;
  return "$" + n.toFixed(n > 0 && n < 0.01 ? 4 : 2);
}

function cut(full: number, kept: number): number {
  return full > 0 ? Math.round((100 * (full - kept)) / full) : 0;
}

const WORKFLOWS = [
  {
    id: "agent-spec-wf-rca",
    label: "RCA",
    placeholder: "PROJ-123",
    hint: "Jira issue key",
    validate: (v: string) => /^[A-Z][A-Z0-9]+-\d+$/.test(v.trim()),
    steps: ["gather context", "parse logs", "root cause", "report"],
  },
  {
    id: "agent-spec-wf-pr-review",
    label: "PR review",
    placeholder: "feature/my-branch",
    hint: "Branch name vs base",
    validate: (v: string) => v.trim().length >= 2,
    steps: ["diff summary", "deep review", "validation"],
  },
  {
    id: "agent-spec-wf-fix-plan",
    label: "Fix plan",
    placeholder: "run id or RCA text",
    hint: "Prior RCA run id or root cause",
    validate: (v: string) => v.trim().length >= 3,
    steps: ["scope fix", "test plan", "approval gate"],
  },
  {
    id: "agent-spec-wf-eval",
    label: "Eval",
    placeholder: "path/to/golden.csv",
    hint: "Golden ticket CSV",
    validate: (v: string) => v.trim().endsWith(".csv") && v.trim().length > 5,
    steps: ["load golden", "score runs", "report"],
  },
  {
    id: "agent-spec-wf-example",
    label: "Example",
    placeholder: "(optional) smoke prompt",
    hint: "Read-only smoke test",
    validate: () => true,
    steps: ["gather", "analyze", "summarize"],
  },
] as const;

function median(nums: number[]): number {
  if (!nums.length) return 0;
  const s = [...nums].sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : Math.round((s[mid - 1] + s[mid]) / 2);
}

const INPUT_HELP: Record<string, string> = {
  "agent-spec-wf-rca": "Expected a Jira key such as PROJ-123.",
  "agent-spec-wf-pr-review": "Expected a branch name.",
  "agent-spec-wf-fix-plan": "Expected a run id or the root-cause text (3+ characters).",
  "agent-spec-wf-eval": "Expected a path ending in .csv.",
};

function WorkflowCards({ onLaunched }: { onLaunched: () => void }) {
  const [inputs, setInputs] = useState<Record<string, string>>({});
  const [dryId, setDryId] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ id: string; tone: "ok" | "warn"; text: string } | null>(null);

  const onLaunch = async (id: string) => {
    const raw = (inputs[id] ?? "").trim();
    setBusy(id);
    setMsg(null);
    const res = await apiPost<{ ok?: boolean; job_id?: string; copy_command?: string; error?: string }>(
      `/api/workflows/${id}/start`, { input: raw },
    ).catch((e): { ok?: boolean; error?: string; copy_command?: string } => ({ ok: false, error: String(e) }));
    setBusy(null);
    if (res.ok && "job_id" in res && res.job_id) {
      setMsg({ id, tone: "ok", text: `Started job ${res.job_id}. The run shows in the list below once its first step is recorded.` });
      onLaunched();
      return;
    }
    const cmd = res.copy_command || `/agent-spec-hub-runner ${id} ${raw}`;
    const copied = await copyText(cmd);
    setMsg({ id, tone: "warn", text: `${res.error === "cli_missing" ? "No agent CLI on this machine" : `Could not start: ${res.error ?? "unknown error"}`}. Run it in Cursor instead${copied ? " (copied)" : ""}: ${cmd}` });
  };

  return (
    <section className="space-y-3">
      <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
        {WORKFLOWS.map((wf) => {
          const raw = inputs[wf.id] ?? "";
          const valid = wf.validate(raw);
          return (
            <Card key={wf.id} className="flex flex-col p-3 text-sm">
              <p className="font-medium">{wf.label}</p>
              <p className="mb-2 text-xs text-muted-foreground">{wf.hint}</p>
              <input
                aria-label={`${wf.label} input: ${wf.hint}`}
                className="mb-2 w-full rounded-md border border-border bg-background px-2 py-1 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                placeholder={wf.placeholder}
                value={raw}
                onChange={(e) => setInputs((m) => ({ ...m, [wf.id]: e.target.value }))}
                onKeyDown={(e) => { if (e.key === "Enter" && valid && !busy) onLaunch(wf.id); }}
              />
              {!valid && raw.length > 0 ? <p className="mb-2 text-xs text-warning">{INPUT_HELP[wf.id] ?? "Invalid input."}</p> : null}
              {dryId === wf.id && (
                <ol className="mb-2 list-decimal space-y-0.5 rounded-md bg-background py-2 pl-7 pr-2 text-[11px] text-muted-foreground" aria-label={`${wf.label} steps`}>
                  {wf.steps.map((st) => <li key={st}>{st}</li>)}
                </ol>
              )}
              <div className="mt-auto flex gap-2">
                <Button type="button" size="sm" variant="subtle" aria-expanded={dryId === wf.id}
                  onClick={() => setDryId(dryId === wf.id ? null : wf.id)} title="Show the steps this workflow would run; nothing is started">
                  {dryId === wf.id ? "Hide steps" : "Dry-run"}
                </Button>
                <Button type="button" size="sm" onClick={() => onLaunch(wf.id)} disabled={!valid || busy !== null}>
                  {busy === wf.id ? "Starting…" : "Launch"}
                </Button>
              </div>
              {msg?.id === wf.id ? <p role="status" className={`mt-2 break-words text-xs ${msg.tone === "ok" ? "text-success" : "text-warning"}`}>{msg.text}</p> : null}
            </Card>
          );
        })}
      </div>
    </section>
  );
}

export function Runs() {
  const runs = useQuery({ queryKey: ["wf-runs"], queryFn: () => apiGet<{ runs: RunRow[] }>("/api/runs?limit=200"), refetchInterval: 10_000 });
  // Plain chat requests already live under Requests; this list is only hub-runner workflow runs.
  const wf = (runs.data?.runs ?? []).filter((r) => r.workflow_id);
  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-lg font-semibold">Workflow runs</h1>
        <p className="text-xs text-muted-foreground">Multi-step skills run by <code>/agent-spec-hub-runner</code>: each run with its steps, subagents and tokens. Launch one here or from Cursor.</p>
      </div>
      <WorkflowCards onLaunched={() => runs.refetch()} />
      <h2 className="text-sm font-medium">Recent runs</h2>
      {runs.isLoading ? <Skeleton lines={6} label="Loading workflow runs" /> : runs.isError ? (
        <p className="text-xs text-danger">Could not load runs: {String(runs.error)}</p>
      ) : !wf.length ? (
        <p className="rounded-lg border border-dashed border-border p-4 text-xs text-muted-foreground">
          No workflow runs yet. Launch one above, or run <code>/agent-spec-hub-runner</code> in Cursor; each run then appears here with its steps, subagents and tokens.
        </p>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border text-sm">
          {wf.map((r) => (
            <li key={r.request_id}>
              <Link to={`/runs/${r.request_id}`} className="flex items-center gap-3 px-3 py-2 hover:bg-muted/40">
                <span className="shrink-0 rounded bg-accent/10 px-1.5 text-[11px] font-medium text-accent">{(r.workflow_id ?? "").replace(/^agent-spec-wf-/, "")}</span>
                <span className="min-w-0 flex-1 truncate">{(r.prompt || "").replace(/\s+/g, " ").slice(0, 140) || <span className="font-mono text-muted-foreground">{r.request_id.slice(0, 12)}</span>}</span>
                <span className="shrink-0 text-xs text-muted-foreground">
                  {r.status} · <Num p="measured">{r.step_count ?? 0}</Num> {pl(r.step_count ?? 0, "step")} · <Num p={rowProv(r)}>{fmtTokens(r.tokens_total)}</Num> tok{r.started ? <> · <time dateTime={r.started}>{relTime(r.started)}</time></> : null}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function RunDetail() {
  const { id = "" } = useParams();
  const [detail, setDetail] = useState<RunDetailPayload | null>(null);
  const [events, setEvents] = useState<{ events: unknown[] } | null>(null);
  const [tab, setTab] = useState<"inspector" | "subagents">("inspector");
  const [selectedStep, setSelectedStep] = useState<Step | null>(null);

  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setDetail(null);
    setError(null);
    apiGet<RunDetailPayload>(`/api/runs/${id}`).then(setDetail).catch((e) => setError(String(e?.message ?? e)));
    apiGet<{ events: unknown[] }>(`/api/runs/${id}/events`).then(setEvents).catch(() => setEvents({ events: [] }));
  }, [id]);

  useEffect(() => {
    const first = detail?.steps?.[0];
    if (first && !selectedStep) setSelectedStep(first);
  }, [detail, selectedStep]);

  const health = useMemo(() => {
    const agents = detail?.subagents ?? [];
    const byType: Record<string, { total: number; failed: number; latencies: number[] }> = {};
    for (const a of agents) {
      const key = a.agent || "unknown";
      const bucket = byType[key] ?? { total: 0, failed: 0, latencies: [] };
      bucket.total += 1;
      if (a.status === "failed") bucket.failed += 1;
      if (a.latency_ms != null) bucket.latencies.push(a.latency_ms);
      byType[key] = bucket;
    }
    return Object.entries(byType).map(([agent, s]) => ({
      agent,
      failureRate: s.total ? Math.round((100 * s.failed) / s.total) : 0,
      medianLatencyMs: median(s.latencies),
      samples: s.total,
    }));
  }, [detail?.subagents]);

  const waterfall = detail?.waterfall ?? [];
  const critical = new Set(detail?.critical_path?.steps ?? []);
  const stepProv = rowProv(detail?.run as { source?: string; tokens_estimated?: number } | undefined);

  if (error || !detail) {
    return (
      <div className="space-y-3">
        <Link to="/runs" className="text-xs text-muted-foreground hover:text-foreground">← Workflow runs</Link>
        <h1 className="break-all text-xl font-semibold">Run {id}</h1>
        {error ? (
          <p className="rounded-lg border border-dashed border-border p-4 text-xs text-muted-foreground">
            {/404|not found/i.test(error) ? "No workflow run with this id is recorded in this project." : `Could not load the run: ${error}`}
          </p>
        ) : <Skeleton lines={6} block label="Loading run" />}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <Link to="/runs" className="text-xs text-muted-foreground hover:text-foreground">← Workflow runs</Link>
      <h1 className="break-all text-xl font-semibold">Run {id}</h1>
      {detail?.context && (
        <p className="text-xs text-muted-foreground" data-testid="run-context">
          Handoff context: <Num p="measured">{detail.context.context_bytes}</Num> B sent to typed steps instead of{" "}
          <Num p="measured">{detail.context.passthrough_bytes}</Num> B pass-through (
          <Num p="measured">{cut(detail.context.passthrough_bytes, detail.context.context_bytes)}%</Num> less;{" "}
          <Num p="measured">{detail.context.pruned}</Num> of <Num p="measured">{detail.context.steps}</Num> steps pruned)
        </p>
      )}
      <div className="rounded-lg border border-border p-3">
        <p className="mb-2 text-xs text-muted-foreground">Step graph (waterfall)</p>
        {detail.critical_path?.steps.length ? (
          <p className="mb-2 text-xs" data-testid="critical-path">
            <span className="text-muted-foreground">Critical path: </span>
            <span className="font-mono">{detail.critical_path.steps.join(" → ")}</span>{" "}
            <span className="text-muted-foreground">(<Num p="measured">{detail.critical_path.duration_ms}</Num> ms, the longest dependency chain by wall time)</span>
          </p>
        ) : null}
        <ol className="flex flex-wrap gap-2 text-xs">
          {waterfall.map((s) => (
            <li key={`${s.ordinal}-${s.name}`}>
              <button
                type="button"
                aria-label={critical.has(s.name) ? `${s.name}, on the critical path` : undefined}
                className={`rounded border px-2 py-1 ${
                  selectedStep?.name === s.name ? "border-primary bg-primary/10" : "border-border"
                } ${critical.has(s.name) ? "ring-1 ring-warning" : ""}`}
                onClick={() => {
                  const full = detail?.steps?.find((st) => st.name === s.name && st.ordinal === s.ordinal);
                  if (full) setSelectedStep(full);
                }}
              >
                <span className="font-mono">{s.ordinal}.</span> {s.name}{" "}
                <span className={s.status === "failed" ? "text-danger" : "text-success"}>({s.status})</span>
                <span className="ml-1 text-muted-foreground">
                  <Num p={stepProv}>{fmtTokens(s.tokens ?? 0)}</Num> tok · <Num p="measured">{usd(s.cost_usd)}</Num>
                  {s.model ? <> · {s.model}</> : null}
                </span>
              </button>
            </li>
          ))}
        </ol>
      </div>
      <div className="rounded-lg border border-border">
        <div className="flex border-b border-border text-xs">
          <button
            type="button"
            className={`px-3 py-2 ${tab === "inspector" ? "border-b border-primary text-primary" : "text-muted-foreground"}`}
            onClick={() => setTab("inspector")}
          >
            Inspector
          </button>
          <button
            type="button"
            className={`px-3 py-2 ${tab === "subagents" ? "border-b border-primary text-primary" : "text-muted-foreground"}`}
            onClick={() => setTab("subagents")}
          >
            Subagent health
          </button>
        </div>
        <div className="p-3 text-xs">
          {tab === "inspector" && selectedStep && (
            <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              <div>
                <dt className="text-muted-foreground">Step</dt>
                <dd>{selectedStep.name}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Kind</dt>
                <dd>{selectedStep.kind}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Status</dt>
                <dd>{selectedStep.status}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Latency</dt>
                <dd><Num p="measured">{selectedStep.duration_ms ?? "—"}</Num> ms</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Tokens in</dt>
                <dd><Num p={stepProv}>{selectedStep.tokens_input ?? 0}</Num></dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Tokens out</dt>
                <dd><Num p={stepProv}>{selectedStep.tokens_output ?? 0}</Num></dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Model</dt>
                <dd>{selectedStep.model ?? "not recorded"}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Cost</dt>
                <dd><Num p="measured">{usd(selectedStep.cost_usd)}</Num></dd>
              </div>
              {selectedStep.needs?.length ? (
                <div>
                  <dt className="text-muted-foreground">Needs</dt>
                  <dd className="font-mono">{selectedStep.needs.join(", ")}</dd>
                </div>
              ) : null}
              {selectedStep.writes?.length ? (
                <div className="col-span-2 sm:col-span-3" data-testid="step-writes">
                  <dt className="text-muted-foreground">Writes{selectedStep.writes_from ? ` (${selectedStep.writes_from})` : ""}</dt>
                  <dd className="font-mono break-all">{selectedStep.writes.join(", ")}</dd>
                </div>
              ) : null}
              {selectedStep.waited_for?.length ? (
                <div className="col-span-2 sm:col-span-3" data-testid="step-waited">
                  <dt className="text-muted-foreground">Waited behind</dt>
                  <dd>
                    {selectedStep.waited_for.map((w) => (
                      <span key={w.step} className="mr-3">
                        <span className="font-mono">{w.step}</span>{" "}
                        <span className="text-muted-foreground">
                          {w.shared.length ? <>shares <span className="font-mono">{w.shared.join(", ")}</span></> : selectedStep.sequential ? "run in sequence" : ""}
                        </span>
                      </span>
                    ))}
                  </dd>
                </div>
              ) : null}
              <div>
                <dt className="text-muted-foreground">Bytes in</dt>
                <dd><Num p="measured">{selectedStep.bytes_in ?? 0}</Num></dd>
              </div>
              {selectedStep.context && (
                <div>
                  <dt className="text-muted-foreground">Context ({selectedStep.context.schema})</dt>
                  <dd title={selectedStep.context.reason ?? undefined}>
                    {selectedStep.context.pruned ? (
                      <>
                        <Num p="measured">{selectedStep.context.context_bytes}</Num> of{" "}
                        <Num p="measured">{selectedStep.context.passthrough_bytes}</Num> B
                      </>
                    ) : (
                      <>not pruned: <Num p="measured">{selectedStep.context.passthrough_bytes}</Num> B</>
                    )}
                  </dd>
                </div>
              )}
            </dl>
          )}
          {tab === "subagents" && (
            <table className="w-full text-left">
              <thead className="text-muted-foreground">
                <tr>
                  <th className="py-1">Type</th>
                  <th>Failure %</th>
                  <th>Median latency</th>
                  <th>n</th>
                </tr>
              </thead>
              <tbody>
                {health.map((h) => (
                  <tr key={h.agent} className="border-t border-border">
                    <td className="py-1">{h.agent}</td>
                    <td><Num p="measured">{h.failureRate}%</Num></td>
                    <td><Num p="measured">{h.medianLatencyMs}</Num> ms</td>
                    <td><Num p="measured">{h.samples}</Num></td>
                  </tr>
                ))}
                {!health.length && <tr><td colSpan={4} className="py-2 text-muted-foreground">No subagent runs</td></tr>}
              </tbody>
            </table>
          )}
        </div>
      </div>
      <div className="rounded-lg border border-border p-3 text-xs">
        <p className="mb-2 text-muted-foreground">Live events (<Num p="measured">{events?.events?.length ?? 0}</Num>)</p>
        <pre className="max-h-48 overflow-auto">{JSON.stringify(events?.events?.slice(0, 20), null, 2)}</pre>
      </div>
    </div>
  );
}
