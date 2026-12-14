import { Button } from "../components/ui/button";
import { Card, Empty } from "../components/ui/card";
import { useEffect, useState, useMemo, useRef } from "react";
import { Link, useParams, useNavigate, useSearchParams } from "react-router-dom";
import { apiGet } from "../api/client";
import type { SessionContextData } from "../api/traces";
import { ContextExplorer } from "../features/ContextExplorer";
import { SessionSavingsCard, type SessionSavings } from "../features/SkillSavings";
import { SessionCompare, type CompareResult } from "../features/SessionCompare";
import { Play } from "lucide-react";
import { Breadcrumbs } from "../components/Breadcrumbs";
import { ContextGalaxy } from "../features/ContextGalaxy";
import { Skeleton } from "../components/ui/skeleton";

type SessionRow = {
  session_id: string;
  runs: number;
  tokens: number;
  workspace?: string;
  grade?: string;
  started?: string;
};


export { ConversationList as Sessions } from "../features/ConversationList";

export function SessionDetail() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [data, setData] = useState<{
    session_id?: string;
    story?: { request_id: string; prompt: string; steps?: { name: string; kind: string }[]; tokens_input?: number; tokens_output?: number }[];
    session_savings?: SessionSavings | null;
  } | null>(null);
  const [cursorMsgs, setCursorMsgs] = useState<{ role: "user" | "assistant"; text: string; turn: number }[]>([]);
  const [ctxData, setCtxData] = useState<SessionContextData | null>(null);
  const [ctxError, setCtxError] = useState<string | null>(null);
  const [ctxLoading, setCtxLoading] = useState(true);

  const rawTab = searchParams.get("tab");
  const rawTurn = Number(searchParams.get("turn"));
  const initialTurn = Number.isFinite(rawTurn) && rawTurn > 0 ? rawTurn : null;
  const tab: "context" | "timeline" | "savings" | "compare" | "galaxy" =
    rawTab === "timeline" || rawTab === "savings" || rawTab === "compare" || rawTab === "context" || rawTab === "galaxy"
      ? rawTab
      : "context";
  const setTab = (next: "context" | "timeline" | "savings" | "compare" | "galaxy", turnNum?: number) => {
    const params: Record<string, string> = { tab: next };
    if (turnNum && turnNum > 0) params.turn = String(turnNum);
    setSearchParams(params, { replace: true });
  };
  const [compareTarget, setCompareTarget] = useState("");
  const [allSessions, setAllSessions] = useState<SessionRow[]>([]);
  const [compareResult, setCompareResult] = useState<CompareResult | null>(null);
  const [compareError, setCompareError] = useState<string | null>(null);

  const activeIdRef = useRef(id);
  activeIdRef.current = id;

  const loadContext = (nodeCap?: number) => {
    const reqId = id;
    if (!reqId) return;
    setCtxLoading(true);
    setCtxError(null);
    const qs = nodeCap ? `?node_cap=${nodeCap}` : "";
    apiGet<SessionContextData>(`/api/sessions/${encodeURIComponent(reqId)}/context${qs}`)
      .then((res) => {
        if (activeIdRef.current === reqId) setCtxData(res);
      })
      .catch((err) => {
        if (activeIdRef.current === reqId) {
          setCtxError(err instanceof Error ? err.message : "Context breakdown unavailable");
        }
      })
      .finally(() => {
        if (activeIdRef.current === reqId) setCtxLoading(false);
      });
  };

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setCursorMsgs([]);
    setCtxData(null);
    setCtxError(null);
    setCompareTarget("");
    setCompareResult(null);
    if (id) {
      loadContext();
      apiGet(`/api/sessions/${encodeURIComponent(id)}`)
        .then((res) => {
          if (!cancelled) setData(res as any);
        })
        .catch(() => {
          apiGet<{ messages?: { role: "user" | "assistant"; text: string; turn: number }[] }>(`/api/cursor/session/${encodeURIComponent(id)}`)
            .then((res) => {
              if (!cancelled && Array.isArray(res?.messages)) setCursorMsgs(res.messages);
            })
            .catch(() => {});
        });
    }
    apiGet<{ sessions: SessionRow[] }>("/api/sessions")
      .then((res) => {
        if (!cancelled) setAllSessions(res.sessions || []);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [id]);

  // The largest single request's input is the most context the model held at once.
  const peakContext = useMemo(() => Math.max(0, ...(data?.story || []).map((r) => r.tokens_input || 0)), [data]);
  const contextThreshold = 80000;
  const contextPct = Math.min(100, Math.round((peakContext / contextThreshold) * 100));

  function runCompare() {
    if (!compareTarget || !id) return;
    apiGet<CompareResult>(`/api/compare?a=${encodeURIComponent(id)}&b=${encodeURIComponent(compareTarget)}`)
      .then((r) => { setCompareResult(r); setCompareError(null); })
      .catch((e) => { setCompareResult(null); setCompareError(String(e?.message ?? e)); });
  }

  return (
    <div className="space-y-6">
      <Breadcrumbs current={tab === "savings" ? "Chat savings" : "Chat"} />
      {/* Detail Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-4">
        <div>
          <div className="flex items-center gap-2">
            <Link to="/chats" className="text-xs text-muted-foreground hover:text-foreground">
              ← Chats
            </Link>
            <span className="text-muted-foreground/70">/</span>
            <span className="font-mono text-xs font-semibold text-foreground/85">{id}</span>
          </div>
          <h1 className="mt-1 text-xl font-semibold text-foreground">Chat analysis</h1>
        </div>

        <div className="flex items-center gap-2">
          <Button
            type="button"
            size="sm"
            onClick={() => navigate("/console")}
          >
            <Play size={13} />
            Continue chat in Console
          </Button>
        </div>
      </div>

      {/* Context Gauge (§4.2 / CP-024): only when the chat recorded token counts; 0 would read as "healthy" */}
      {peakContext > 0 && (
      <Card className="p-4 space-y-2">
        <div className="flex items-center justify-between text-xs">
          <div className="flex items-center gap-2">
            <span className="font-medium text-foreground/85">Context gauge</span>
            <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground" data-figure-exempt>
              S-004 Nudge Rule
            </span>
          </div>
          <span className="font-mono tabular-nums text-foreground/85">
            {peakContext.toLocaleString()} / {contextThreshold.toLocaleString()} tokens ({contextPct}%)
          </span>
        </div>
        <div className="relative h-2.5 w-full overflow-hidden rounded-full bg-muted">
          <div
            className={`h-full transition-all ${
              contextPct > 90 ? "bg-warning" : "bg-primary"
            }`}
            style={{ width: `${contextPct}%` }}
          />
          {/* Nudge marker at 100% */}
          <div
            className="absolute top-0 bottom-0 w-0.5 bg-danger"
            style={{ left: "100%" }}
            title="S-004 Nudge threshold (80k)"
          />
        </div>
        {contextPct >= 100 ? (
          <p className="text-[11px] text-warning">
            A request passed the compact threshold; the S-004 compact nudge applies.
          </p>
        ) : (
          <p className="text-[11px] text-muted-foreground">
            Largest request stayed under the compact threshold.
          </p>
        )}
      </Card>
      )}

      {/* Navigation Tabs */}
      <div className="flex gap-4 border-b border-border text-xs">
        <button
          type="button"
          className={`pb-2 font-medium border-b-2 transition-colors ${
            tab === "context"
              ? "border-primary text-primary"
              : "border-transparent text-muted-foreground hover:text-foreground"
          }`}
          onClick={() => setTab("context")}
        >
          Context Explorer
        </button>
        <button
          type="button"
          className={`pb-2 font-medium border-b-2 transition-colors ${
            tab === "timeline"
              ? "border-primary text-primary"
              : "border-transparent text-muted-foreground hover:text-foreground"
          }`}
          onClick={() => setTab("timeline")}
        >
          Timeline & turns
        </button>
        <button
          type="button"
          className={`pb-2 font-medium border-b-2 transition-colors ${
            tab === "savings"
              ? "border-primary text-primary"
              : "border-transparent text-muted-foreground hover:text-foreground"
          }`}
          onClick={() => setTab("savings")}
        >
          Savings
        </button>
        <button
          type="button"
          className={`pb-2 font-medium border-b-2 transition-colors ${
            tab === "compare"
              ? "border-primary text-primary"
              : "border-transparent text-muted-foreground hover:text-foreground"
          }`}
          onClick={() => setTab("compare")}
        >
          A/B compare
        </button>
        <button
          type="button"
          className={`pb-2 font-medium border-b-2 transition-colors ${
            tab === "galaxy"
              ? "border-primary text-primary"
              : "border-transparent text-muted-foreground hover:text-foreground"
          }`}
          onClick={() => setTab("galaxy")}
          data-figure-exempt
        >
          3D context
        </button>
      </div>

      {tab === "galaxy" && <ContextGalaxy sessionId={id} />}

      {/* Tab: Context Explorer */}
      {tab === "context" && (
        ctxLoading && !ctxData ? (
          <Card><Skeleton lines={6} block label="Loading Cursor context tree and per-turn breakdown" /></Card>
        ) : ctxData ? (
          <ContextExplorer
            key={`${ctxData.session_id}:${initialTurn ?? ""}`}
            data={ctxData}
            initialTurn={initialTurn}
            onRequestFullTree={() => loadContext(2000)}
          />
        ) : (
          <Card className="p-6">
            <Empty
              title="No context breakdown found for this session"
              hint={ctxError || "Cursor has not written context usage data or transcripts for this session id."}
            />
          </Card>
        )
      )}

      {/* Tab: Timeline */}
      {tab === "timeline" && (
        <div className="space-y-3">
          {(data?.story || []).length > 0 ? (
            (data?.story || []).map((req, i) => {
              const recordedTok = (req.tokens_input || 0) + (req.tokens_output || 0);
              const chartTok = ctxData?.turns_chart?.[i]?.total_tokens || 0;
              const tok = recordedTok > 0 ? recordedTok : chartTok;
              const tokProv = recordedTok > 0 ? "measured" : (ctxData?.turns_chart?.[i]?.provenance ?? "estimated");
              return (
                <Card
                  key={req.request_id || i}
                  className="p-4 space-y-2 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-muted-foreground">Turn #{i + 1}</span>
                    <div className="flex flex-wrap items-center gap-2">
                      {tok > 0 ? (
                        <span className="font-mono text-muted-foreground" data-provenance={tokProv}>
                          {tok.toLocaleString()} tokens
                        </span>
                      ) : null}
                      <Button size="sm" variant="outline" className="h-6 px-2 text-[11px]" onClick={() => setTab("context", i + 1)}>
                        Inspect in Context Explorer
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="h-6 px-2 text-[11px]"
                        onClick={() => navigate(`/console?prompt=${encodeURIComponent(`Explain turn #${i + 1} ("${(req.prompt || "").slice(0, 240)}") of session ${id} and suggest improvements.`)}`)}
                      >
                        Ask in Console
                      </Button>
                    </div>
                  </div>
                  <p className="font-sans text-foreground bg-background p-2.5 rounded-lg border border-border">
                    {req.prompt || "(no prompt recorded)"}
                  </p>
                  {req.steps && req.steps.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {req.steps.map((st, j) => (
                        <span
                          key={j}
                          className="rounded bg-muted px-2 py-0.5 text-[11px] font-mono text-foreground/85"
                        >
                          {st.name}
                        </span>
                      ))}
                    </div>
                  )}
                </Card>
              );
            })
          ) : (ctxData?.turns_chart || []).length > 0 ? (
            (ctxData?.turns_chart || []).map((t) => {
              const userText = cursorMsgs.filter((m) => m.turn === t.turn && m.role === "user").map((m) => m.text).join("\n").trim();
              const promptDisplay = userText || t.title || "(no prompt recorded)";
              return (
                <Card key={t.turn} className="p-4 space-y-2 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-muted-foreground">Turn #{t.turn}</span>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-muted-foreground" data-provenance={t.provenance}>
                        {t.total_tokens.toLocaleString()} tokens
                      </span>
                      <Button size="sm" variant="outline" className="h-6 px-2 text-[11px]" onClick={() => setTab("context", t.turn)}>
                        Inspect in Context Explorer
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="h-6 px-2 text-[11px]"
                        onClick={() => navigate(`/console?prompt=${encodeURIComponent(`Explain turn #${t.turn} ("${promptDisplay.slice(0, 240)}") of session ${id} and suggest improvements.`)}`)}
                      >
                        Ask in Console
                      </Button>
                    </div>
                  </div>
                  <p data-figure-exempt className="whitespace-pre-wrap font-sans text-foreground bg-background p-2.5 rounded-lg border border-border">
                    {promptDisplay}
                  </p>
                </Card>
              );
            })
          ) : (
            <Card className="p-6">
              <Empty title="No turn timeline recorded" hint="Open Context Explorer to inspect the session tree and breakdown." />
            </Card>
          )}
        </div>
      )}

      {/* Tab: Savings — the same per-chat model the request page and the chat list use */}
      {tab === "savings" && (
        data?.session_savings && !data.session_savings.error && data.session_savings.kept_out
          ? <div className="grid gap-4 lg:grid-cols-2"><SessionSavingsCard s={data.session_savings} /></div>
          : <Card className="p-5 text-xs text-muted-foreground">
              No savings recorded for this chat. Savings come from hook-recorded tool calls (graph queries, ranged reads,
              subagents, targeted edits); chats read only from Cursor's own history carry no tool sizes.
            </Card>
      )}

      {/* Tab: A/B Compare */}
      {tab === "compare" && (
        <Card className="space-y-4 p-5 text-xs">
          <div>
            <h3 className="text-sm font-semibold text-foreground">A/B Session Comparison</h3>
            <p className="text-muted-foreground">
              Pick another session to compare tokens, outcome signals, review quality and injected context
            </p>
          </div>

          <div className="flex gap-2">
            <select
              className="flex-1 rounded-lg border border-border bg-card p-2 text-xs text-foreground"
              value={compareTarget}
              onChange={(e) => setCompareTarget(e.target.value)}
            >
              <option value="">Select a session to compare against...</option>
              {allSessions
                .filter((s) => s.session_id !== id)
                .map((s) => (
                  <option key={s.session_id} value={s.session_id} data-provenance="measured">
                    {s.session_id} ({s.runs} turns, {s.tokens.toLocaleString()} tok)
                  </option>
                ))}
            </select>
            <Button
              type="button"
              size="sm"
              disabled={!compareTarget}
              onClick={runCompare}
            >
              Compare
            </Button>
          </div>

          {compareError ? <p role="alert" className="text-xs text-danger">Could not compare: {compareError}</p> : null}
          {compareResult && <SessionCompare result={compareResult} />}
        </Card>
      )}
    </div>
  );
}
