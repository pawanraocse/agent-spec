import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Copy, Gauge, Pause, Play, Rewind } from "lucide-react";
import { harnessOff, type RequestDetail, type Span } from "../api/traces";
import { Num, Prov } from "../components/Num";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Empty } from "../components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { copyText, fmtMs } from "../lib/utils";
import { statusTone } from "./kinds";
import { ContextChip, ContextMeter } from "./ContextMeter";
import { Impact } from "./Impact";
import { Outcome } from "./Outcome";
import { SpanInspector } from "./SpanInspector";
import { timeBounds } from "./spanTree";
import { Waterfall } from "./Waterfall";
import { CopyButton } from "../components/CopyButton";
import { useSearchParams } from "react-router-dom";
import { Breadcrumbs } from "../components/Breadcrumbs";

const OrchestrationGraph = lazy(() => import("./OrchestrationGraph"));
const SPEEDS = [1, 4, 16];

/** DV-034: replay a trace at real speed (or faster) — spans appear at their recorded offsets. */
function useReplay(spans: Span[]) {
  const [lo, hi] = useMemo(() => timeBounds(spans), [spans]);
  const [at, setAt] = useState<number | null>(null);
  const [speed, setSpeed] = useState(1);
  const [playing, setPlaying] = useState(false);
  const raf = useRef<number | null>(null);
  useEffect(() => {
    if (!playing) return;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = (now - last) * speed;
      last = now;
      setAt((cur) => {
        const next = (cur ?? 0) + dt;
        if (next >= hi - lo) {
          setPlaying(false);
          return hi - lo;
        }
        return next;
      });
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
    return () => {
      if (raf.current) cancelAnimationFrame(raf.current);
    };
  }, [playing, speed, lo, hi]);
  const visible = useMemo(() => {
    if (at === null) return spans;
    const cut = lo + at;
    return spans
      .filter((s) => !s.start || new Date(s.start).getTime() <= cut)
      .map((s) => {
        const end = s.end ? new Date(s.end).getTime() : null;
        return end !== null && end > cut ? { ...s, status: "running", end: null } : s;
      });
  }, [spans, at, lo]);
  return {
    visible, at, total: hi - lo, speed, playing,
    start: () => { setAt(0); setPlaying(true); },
    toggle: () => setPlaying((p) => !p),
    stop: () => { setPlaying(false); setAt(null); },
    cycleSpeed: () => setSpeed((s) => SPEEDS[(SPEEDS.indexOf(s) + 1) % SPEEDS.length]),
  };
}

export function RequestView({ detail }: { detail: RequestDetail }) {
  const { trace, spans, responses, review } = detail;
  // H-076: the open span is in the URL (`span`), so the breadcrumb trail and the back button
  // return to it, and a shared link opens it.
  const [params, setParams] = useSearchParams();
  const [sel, setSelState] = useState<{ span: Span; members: Span[] } | null>(() => {
    const id = params.get("span");
    const s = id ? spans.find((x) => x.span_id === id) : undefined;
    return s ? { span: s, members: [s] } : null;
  });
  const setSel = (v: { span: Span; members: Span[] } | null) => {
    setSelState(v);
    const next = new URLSearchParams(params);
    if (v) next.set("span", v.span.span_id);
    else next.delete("span");
    setParams(next, { replace: true });
  };
  const [hover, setHover] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const replay = useReplay(spans);
  const shown = replay.visible;
  const prov = trace.provenance;
  const reviewPrompt = `/agent-spec-session-review ${trace.session_id}`;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="border-b border-border px-5 py-3">
        <Breadcrumbs current={sel ? "Request · span" : "Request"} />
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="line-clamp-2 text-sm font-medium" title={trace.prompt ?? ""}>{(trace.prompt || "(prompt not captured)").slice(0, 200)}</p>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
              <span title={trace.status_reason ?? undefined}><Badge tone={statusTone(trace.status)}>{trace.status}</Badge></span>
              {trace.status_reason ? <span>{trace.status_reason}</span> : null}
              {trace.origin === "cli" ? <span title="Run through cursor-agent (a script or probe); it never appears in Cursor's chat list">CLI run</span> : null}
              {harnessOff(trace) ? <Badge tone="warning" title="A/B control arm: no digest, no graph tools, no guard">harness off</Badge> : trace.origin === "local" ? <Badge tone="success">harness on</Badge> : null}
              {trace.prompt_source === "transcript" ? <span title="Cursor fired no prompt hook (headless run); the prompt was read from its transcript">prompt from transcript</span> : null}
              <span>Duration <Num p={prov} className="text-foreground">{fmtMs(trace.duration_ms)}</Num></span>
              {trace.model ? <span>Model <span className="font-mono text-foreground">{trace.model}</span></span> : null}
              {trace.cursor_version && trace.origin !== "local" ? <span>Cursor <span className="font-mono text-foreground">{trace.cursor_version}</span></span> : null}
              <span>Spans <Num p="measured" className="text-foreground">{trace.span_count}</Num></span>
              {detail.context?.budget ? <span className="inline-flex items-center gap-1">Context <ContextChip b={detail.context.budget} /></span> : null}
              {trace.skills.map((s) => <Badge key={s} tone="accent" className="normal-case">/{s}</Badge>)}
              <Prov p={prov} />
              {trace.source === "cursor_store" ? <span title="Read from Cursor's local database; not a documented interface">Cursor local store (unofficial)</span> : null}
              {replay.at !== null ? <Badge tone="warning">Recorded · replay</Badge> : null}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {replay.at === null ? (
              <Button size="sm" variant="outline" onClick={replay.start} title="Replay this request at recorded speed"><Play size={12} />Replay</Button>
            ) : (
              <>
                <Button size="icon" variant="outline" onClick={replay.toggle} aria-label={replay.playing ? "Pause" : "Play"}>{replay.playing ? <Pause size={13} /> : <Play size={13} />}</Button>
                <Button size="sm" variant="outline" onClick={replay.cycleSpeed} aria-label="Replay speed"><Gauge size={12} />{replay.speed}×</Button>
                <Button size="icon" variant="ghost" onClick={replay.stop} aria-label="Stop replay"><Rewind size={13} /></Button>
              </>
            )}
          </div>
        </div>
        {replay.at !== null ? (
          <div className="mt-2 h-1 overflow-hidden rounded bg-muted">
            <div className="h-full bg-warning transition-[width]" style={{ width: `${Math.min(100, (replay.at / Math.max(replay.total, 1)) * 100)}%` }} />
          </div>
        ) : null}
      </header>

      <Tabs defaultValue={detail.impact && !detail.impact.error ? "impact" : "graph"} className="flex min-h-0 flex-1 flex-col">
        <div className="flex items-center justify-between border-b border-border px-5 py-2">
          <TabsList>
            <TabsTrigger value="impact">Impact {detail.impact?.tokens?.avoided ? <Badge tone="success" className="ml-1"><Num p="estimated">−{detail.impact.tokens.avoided.toLocaleString()}</Num></Badge> : null}</TabsTrigger>
            <TabsTrigger value="graph">Orchestration</TabsTrigger>
            <TabsTrigger value="responses">Responses <span className="ml-1 text-muted-foreground"><Num p="measured">{responses.length}</Num></span></TabsTrigger>
            <TabsTrigger value="context">Context {detail.context?.budget?.verdict === "reset" ? <Badge tone="danger" className="ml-1">reset</Badge> : null}</TabsTrigger>
            <TabsTrigger value="outcome">Outcome {detail.signals && detail.signals.tool_failures.count ? <Badge tone="danger" className="ml-1"><Num p={detail.signals.provenance}>{detail.signals.tool_failures.count}</Num></Badge> : null}{detail.quality?.overall ? <Badge tone="accent" className="ml-1"><Num p="ai_judged">{detail.quality.overall}/5</Num></Badge> : null}</TabsTrigger>
            <TabsTrigger value="review">Review {review?.grade ? <Badge tone="accent" className="ml-1">{review.grade}</Badge> : null}</TabsTrigger>
          </TabsList>
        </div>
        <TabsContent value="impact" className="scrollbar-thin min-h-0 flex-1 overflow-auto px-5 py-4">
          <Impact impact={detail.impact} session={detail.session_savings} harnessOff={harnessOff(trace)} />
        </TabsContent>
        <TabsContent value="graph" className="flex min-h-0 flex-1 flex-col">
          <div className="min-h-[300px] flex-[3] border-b border-border">
            <Suspense fallback={<div className="p-6 text-xs text-muted-foreground">Loading graph…</div>}>
              <OrchestrationGraph spans={shown} provenance={prov} selected={sel?.span.span_id} hovered={hover} onHover={setHover} onSelect={(span, members) => setSel({ span, members })} />
            </Suspense>
          </div>
          <div className="scrollbar-thin min-h-[140px] flex-[2] overflow-auto">
            <div className="border-b border-border bg-muted/20 px-4 py-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">Span timeline</div>
            <Waterfall spans={shown} provenance={prov} selected={sel?.span.span_id} hovered={hover} onHover={setHover} onSelect={(span, members) => setSel({ span, members })} />
          </div>
        </TabsContent>
        <TabsContent value="responses" className="scrollbar-thin min-h-0 flex-1 overflow-auto px-5 py-4">
          {responses.length === 0 ? <Empty title="No responses recorded" hint="afterAgentResponse fires when the agent finishes a message; the hook must be registered (install.sh --register)." /> : (
            <ol className="space-y-3">
              {responses.map((r, i) => (
                <li key={r.span_id} className="rounded-lg border border-border bg-card p-3">
                  <div className="mb-1.5 flex items-center justify-between text-[10px] text-muted-foreground">
                    <span>Response <Num p="measured">{i + 1}</Num></span>
                    <time>{r.ts}</time>
                  </div>
                  <p className="whitespace-pre-wrap text-xs leading-relaxed">{r.text}</p>
                </li>
              ))}
            </ol>
          )}
        </TabsContent>
        <TabsContent value="context" className="scrollbar-thin min-h-0 flex-1 overflow-auto px-5 py-4">
          {detail.context ? <div className="max-w-3xl"><ContextMeter ctx={detail.context} currentGeneration={trace.trace_id} sessionId={trace.session_id} /></div> : (
            <Empty title="No context data for this chat" hint="Cursor reports the context size in its local store, and token counts on afterAgentResponse; neither was found for this conversation." />
          )}
        </TabsContent>
        <TabsContent value="outcome" className="scrollbar-thin min-h-0 flex-1 overflow-auto px-5 py-4">
          <Outcome signals={detail.signals} quality={detail.quality} spans={spans} reviewPrompt={reviewPrompt} onPick={(s) => setSel({ span: s, members: [s] })} />
        </TabsContent>
        <TabsContent value="review" className="scrollbar-thin min-h-0 flex-1 overflow-auto px-5 py-4">
          {!review ? (
            <Empty
              title="Not reviewed"
              hint="Reviews are written by the agent-spec-session-review skill, never computed. Paste this into Cursor to have the agent judge this conversation; the result appears here."
              action={
                <Button size="sm" onClick={async () => { if (await copyText(reviewPrompt)) { setCopied(true); setTimeout(() => setCopied(false), 1500); } }}>
                  <Copy size={12} />{copied ? "Copied" : reviewPrompt}
                </Button>
              }
            />
          ) : (
            <div className="space-y-4">
              <div className="flex items-start gap-4">
                <div className="flex h-14 w-14 items-center justify-center rounded-lg bg-accent/10 text-2xl font-bold text-accent" data-provenance="ai_judged">{review.grade ?? "?"}</div>
                <div className="min-w-0 text-xs">
                  <div className="flex items-center gap-2"><Prov p="ai_judged" /><span className="font-mono text-muted-foreground">{review.model} · rubric {review.rubric_version}</span></div>
                  <p className="mt-1.5 leading-relaxed">{review.summary}</p>
                </div>
              </div>
              <ul className="space-y-2">
                {(review.findings ?? []).map((f, i) => (
                  <li
                    key={i}
                    onMouseEnter={() => f.span_id && setHover(f.span_id)}
                    onMouseLeave={() => setHover(null)}
                    className="rounded-lg border border-border bg-card p-3 text-xs hover:border-primary/50"
                  >
                    <div className="flex items-center gap-2">
                      <Badge tone={f.severity === "high" ? "danger" : f.severity === "low" ? "neutral" : "warning"}>{f.severity}</Badge>
                      <span className="font-medium">{f.title}</span>
                      <span className="ml-auto font-mono text-[10px] text-muted-foreground">{f.category}</span>
                    </div>
                    {f.detail ? <p className="mt-1.5 text-muted-foreground">{f.detail}</p> : null}
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      {f.span_id ? (
                        <button type="button" className="font-mono text-[10px] text-primary hover:underline" onClick={() => {
                          const s = spans.find((x) => x.span_id === f.span_id);
                          if (s) setSel({ span: s, members: [s] });
                        }}>{f.span_id}</button>
                      ) : null}
                      {f.fix_prompt ? <CopyButton variant="subtle" iconSize={11} text={f.fix_prompt}>Copy fix prompt</CopyButton> : null}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </TabsContent>
      </Tabs>
      <SpanInspector span={sel?.span ?? null} members={sel?.members ?? []} trace={trace} onClose={() => setSel(null)} />
    </div>
  );
}
