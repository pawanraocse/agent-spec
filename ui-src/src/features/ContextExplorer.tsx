import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Bot,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Copy,
  FileCode2,
  FolderOpen,
  Layers,
  MessageSquare,
  Search,
  Sparkles,
  Terminal,
  User,
  Wrench,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiPost } from "../api/client";
import type {
  ContextCategoryNode,
  ContextTreeNode,
  ExplainTurnResult,
  SessionContextData,
} from "../api/traces";
import { Num, Prov } from "../components/Num";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Card, Empty } from "../components/ui/card";
import { cn, copyText, fmtTokens } from "../lib/utils";
import { CONTEXT_CATEGORIES, verdictTone } from "./ContextMeter";

const COMPACT_CMD = "/agent-spec-compact";
const PAGE_CHILD_LIMIT = 25;

const CAT_COLORS = new Map(CONTEXT_CATEGORIES.map((c) => [c.id, c.color]));

const BLOAT_LABELS: Record<string, { label: string; tone: "warning" | "danger" }> = {
  heavy_rule: { label: "heavy rule", tone: "warning" },
  heavy_rules_total: { label: "heavy rules total", tone: "warning" },
  heavy_tool_result: { label: "heavy output", tone: "danger" },
  whole_file_read: { label: "whole-file read", tone: "warning" },
  repeated_tool: { label: "repeated tool", tone: "warning" },
  heavy_turn: { label: "heavy turn", tone: "danger" },
};

function kindIcon(kind: string) {
  switch (kind) {
    case "turn":
      return <MessageSquare size={13} className="shrink-0 text-primary" />;
    case "user_message":
      return <User size={13} className="shrink-0 text-info" />;
    case "assistant_message":
      return <Bot size={13} className="shrink-0 text-success" />;
    case "tool_call_pair":
    case "tool_call":
    case "tool_definition":
      return <Wrench size={13} className="shrink-0 text-warning" />;
    case "tool_result":
      return <Terminal size={13} className="shrink-0 text-muted-foreground" />;
    case "rule":
    case "skill":
      return <FileCode2 size={13} className="shrink-0 text-accent" />;
    case "subagent":
    case "subagent_type":
      return <Layers size={13} className="shrink-0 text-primary" />;
    default:
      return <FolderOpen size={13} className="shrink-0 text-muted-foreground" />;
  }
}

function matchesSearch(node: ContextTreeNode, query: string, bloatOnly: boolean): boolean {
  const q = query.trim().toLowerCase();
  const selfMatch = !q || node.label.toLowerCase().includes(q) || (node.preview ?? "").toLowerCase().includes(q);
  const selfBloat = !bloatOnly || (node.bloat?.length ?? 0) > 0;
  const kids = node.children ?? [];
  if (kids.length === 0) return selfMatch && selfBloat;
  if (selfMatch && !bloatOnly) return true;
  if (selfMatch && selfBloat) return true;
  return kids.some((k) => matchesSearch(k, query, bloatOnly));
}

function collectExpandableIds(categories: ContextCategoryNode[], initial = false): Set<string> {
  const out = new Set<string>();
  const walk = (n: ContextTreeNode) => {
    if ((n.children?.length ?? 0) > 0) {
      out.add(n.id);
      n.children?.forEach(walk);
    }
  };
  categories.forEach((c) => {
    if (initial) {
      if (c.id === "conversation" || c.bloat.length > 0) out.add(c.id);
      if (c.id === "conversation") {
        // Auto-expand bloated turns or the first turn on initial load
        const turns = c.children ?? [];
        const firstBloat = turns.find((t) => (t.bloat?.length ?? 0) > 0);
        if (firstBloat) out.add(firstBloat.id);
        else if (turns[0]) out.add(turns[0].id);
      }
    } else if (c.children.length > 0) {
      out.add(c.id);
      c.children.forEach(walk);
    }
  });
  return out;
}

function BloatBadges({ flags }: { flags?: string[] }) {
  if (!flags || flags.length === 0) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      {flags.slice(0, 3).map((f) => {
        const meta = BLOAT_LABELS[f] ?? { label: f.replace(/_/g, " "), tone: "warning" as const };
        return (
          <Badge key={f} tone={meta.tone} className="text-[10px] py-0">
            {meta.label}
          </Badge>
        );
      })}
    </span>
  );
}

function TreeBranch({
  node,
  depth,
  parentTokens,
  prov,
  expanded,
  onToggle,
  selectedTurn,
  onSelectTurn,
  query,
  bloatOnly,
  sortLargest,
}: {
  node: ContextTreeNode;
  depth: number;
  parentTokens: number;
  prov: "measured" | "estimated";
  expanded: Set<string>;
  onToggle: (id: string) => void;
  selectedTurn: number | null;
  onSelectTurn: (t: number) => void;
  query: string;
  bloatOnly: boolean;
  sortLargest: boolean;
}) {
  const [showAll, setShowAll] = useState(false);
  const rawChildren = node.children ?? [];
  const filtered = useMemo(() => {
    const base = rawChildren.filter((c) => matchesSearch(c, query, bloatOnly));
    if (!sortLargest) return base;
    return [...base].sort((a, b) => b.tokens - a.tokens);
  }, [rawChildren, query, bloatOnly, sortLargest]);

  const hasChildren = filtered.length > 0;
  const forceOpen = query.trim().length > 0 || bloatOnly;
  const isOpen = forceOpen || expanded.has(node.id);
  const isTurn = node.kind === "turn" && typeof node.turn === "number";
  const isSelectedTurn = isTurn && selectedTurn === node.turn;
  const sharePct = parentTokens > 0 ? Math.min(100, (node.tokens / parentTokens) * 100) : 0;
  const visible = showAll ? filtered : filtered.slice(0, PAGE_CHILD_LIMIT);

  return (
    <div>
      <div
        className={cn(
          "group flex items-center gap-2 rounded px-2 py-1.5 text-xs transition-colors hover:bg-muted/60",
          isSelectedTurn && "bg-primary/10 ring-1 ring-inset ring-primary/30",
        )}
        style={{ paddingLeft: `${8 + depth * 16}px` }}
      >
        {hasChildren ? (
          <button
            type="button"
            onClick={() => onToggle(node.id)}
            aria-expanded={isOpen}
            aria-label={isOpen ? `Collapse ${node.label}` : `Expand ${node.label}`}
            className="flex h-5 w-5 shrink-0 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            {isOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          </button>
        ) : (
          <span className="inline-block w-5 shrink-0" aria-hidden />
        )}

        {kindIcon(node.kind)}

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {isTurn ? (
              <button
                type="button"
                data-figure-exempt
                onClick={() => onSelectTurn(node.turn!)}
                className="truncate text-left font-medium text-foreground hover:text-primary hover:underline"
                title={node.preview || node.label}
              >
                {node.label}
              </button>
            ) : (
              <span data-figure-exempt className="truncate font-medium text-foreground" title={node.label}>
                {node.label}
              </span>
            )}
            {node.estimator === "workspace_scan" ? (
              <Badge tone="neutral" className="text-[10px] py-0">
                workspace scan
              </Badge>
            ) : null}
            <BloatBadges flags={node.bloat} />
          </div>
          {isTurn && node.preview ? (
            <p data-figure-exempt className="truncate text-[11px] text-muted-foreground">{node.preview}</p>
          ) : null}
        </div>

        {isTurn ? (
          <Button
            size="sm"
            variant={isSelectedTurn ? "default" : "ghost"}
            className="h-6 px-2 text-[11px]"
            onClick={() => onSelectTurn(node.turn!)}
          >
            <Sparkles size={11} />
            Inspect
          </Button>
        ) : null}

        <div className="hidden w-20 items-center sm:flex" title="Share of parent">
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
            <div className="h-full rounded-full bg-primary/70" style={{ width: `${sharePct}%` }} />
          </div>
        </div>

        <span className="w-16 shrink-0 text-right font-mono text-[11px] font-medium">
          <Num p={prov}>{fmtTokens(node.tokens)}</Num>
        </span>
      </div>

      {hasChildren && isOpen ? (
        <div>
          {visible.map((child) => (
            <TreeBranch
              key={child.id}
              node={child}
              depth={depth + 1}
              parentTokens={Math.max(1, node.tokens)}
              prov={prov}
              expanded={expanded}
              onToggle={onToggle}
              selectedTurn={selectedTurn}
              onSelectTurn={onSelectTurn}
              query={query}
              bloatOnly={bloatOnly}
              sortLargest={sortLargest}
            />
          ))}
          {filtered.length > PAGE_CHILD_LIMIT && !showAll ? (
            <div style={{ paddingLeft: `${28 + (depth + 1) * 16}px` }} className="py-1">
              <Button size="sm" variant="ghost" className="h-6 text-[11px]" onClick={() => setShowAll(true)}>
                Show more (<Num p={prov}>{filtered.length - PAGE_CHILD_LIMIT}</Num> more)
              </Button>
            </div>
          ) : null}
          {node.truncated_children ? (
            <div
              style={{ paddingLeft: `${28 + (depth + 1) * 16}px` }}
              className="py-1 text-[11px] text-muted-foreground"
            >
              … <Num p={prov}>{node.truncated_children}</Num> more items truncated by node cap
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function ContextExplorer({
  data,
  initialTurn,
  onRequestFullTree,
}: {
  data: SessionContextData;
  initialTurn?: number | null;
  onRequestFullTree?: () => void;
}) {
  const { header, categories, turns_chart, budget } = data;

  const initialTurns = (categories.find((c) => c.id === "conversation")?.children ?? []) as ContextTreeNode[];
  const requestedTurn =
    initialTurn && initialTurns.some((t) => t.turn === initialTurn) ? initialTurn : null;
  const defaultTurn =
    requestedTurn ??
    initialTurns.find((t) => (t.bloat?.length ?? 0) > 0)?.turn ??
    initialTurns.find((t) => (t.turn ?? 0) > 0)?.turn ??
    initialTurns[0]?.turn ??
    null;

  const [expanded, setExpanded] = useState<Set<string>>(() => {
    const base = collectExpandableIds(categories, true);
    if (requestedTurn) {
      base.add("conversation");
      base.add(`turn:${requestedTurn}`);
    }
    return base;
  });
  const [focusCat, setFocusCat] = useState<string | null>(null);
  const [selectedTurn, setSelectedTurn] = useState<number | null>(defaultTurn);
  const [searchQuery, setSearchQuery] = useState("");
  const [bloatOnly, setBloatOnly] = useState(false);
  const [sortLargest, setSortLargest] = useState(false);
  const [copiedCmd, setCopiedCmd] = useState(false);
  const [copiedPrompt, setCopiedPrompt] = useState(false);
  const [aiCache, setAiCache] = useState<Record<number, ExplainTurnResult>>({});
  const [aiLoading, setAiLoading] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);

  const toggle = (id: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const pieData = useMemo(
    () =>
      categories
        .filter((c) => c.tokens > 0)
        .map((c) => ({
          catId: c.id,
          name: c.label,
          value: c.tokens,
          pct: c.pct_of_used,
          color: CAT_COLORS.get(c.id) ?? "hsl(var(--primary))",
        })),
    [categories],
  );

  const activeTurnNode = useMemo(
    () => initialTurns.find((t) => t.turn === selectedTurn) ?? null,
    [initialTurns, selectedTurn],
  );

  const visibleCategories = useMemo(() => {
    const q = searchQuery.trim();
    return categories.filter((c) => {
      if (focusCat && c.id !== focusCat) return false;
      if (!q && !bloatOnly) return true;
      const catLabelHit = q && c.label.toLowerCase().includes(q.toLowerCase());
      const catBloatHit = !bloatOnly || c.bloat.length > 0;
      if (catLabelHit && catBloatHit && c.children.length === 0) return true;
      return c.children.some((k) => matchesSearch(k, q, bloatOnly));
    });
  }, [categories, focusCat, searchQuery, bloatOnly]);

  const debugSessionPrompt = useMemo(() => {
    if (activeTurnNode?.diagnosis?.debug_prompt) return activeTurnNode.diagnosis.debug_prompt;
    return `Inspect context usage for session ${data.session_id} (${fmtTokens(header.tokens_used)} used, fixed base ${fmtTokens(header.fixed_tokens)}). Suggest rules or tool-usage optimizations.`;
  }, [activeTurnNode, data.session_id, header.tokens_used, header.fixed_tokens]);

  const runAiExplain = async (turnNumber: number) => {
    setSelectedTurn(turnNumber);
    setAiError(null);
    setAiLoading(true);
    try {
      const res = await apiPost<ExplainTurnResult>(
        `/api/sessions/${encodeURIComponent(data.session_id)}/explain-turn`,
        { turn: turnNumber },
      );
      if (!res.ok) {
        throw new Error(res.error || "Could not explain turn");
      }
      setAiCache((prev) => ({ ...prev, [turnNumber]: res }));
    } catch (e) {
      setAiError(e instanceof Error ? e.message : "Could not explain turn");
    } finally {
      setAiLoading(false);
    }
  };

  const selectTurnAndFocus = (tnum: number) => {
    setSelectedTurn(tnum);
    setFocusCat(null);
    setExpanded((prev) => {
      const next = new Set(prev);
      next.add("conversation");
      next.add(`turn:${tnum}`);
      return next;
    });
  };

  const pctDisplay = header.percent_full !== null ? `${header.percent_full.toFixed(1)}%` : "—";
  const aiResult = selectedTurn !== null ? aiCache[selectedTurn] : undefined;
  const diag = activeTurnNode?.diagnosis;

  return (
    <div className="space-y-4">
      {/* Header Summary Card */}
      <Card className="p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-base font-semibold">{header.title || data.session_id}</h2>
              {header.verdict && header.verdict !== "unknown" ? (
                <Badge tone={header.is_subagent ? "neutral" : verdictTone(header.verdict as "reset" | "carry" | "fresh")}>
                  {header.verdict}
                  {header.breakeven_calls && !header.is_subagent ? (
                    <> · break-even <Num p="estimated">{header.breakeven_calls}</Num> calls</>
                  ) : null}
                </Badge>
              ) : null}
              <Prov p={data.provenance} />
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
              {header.repository ? <span>Repo: <strong className="font-medium text-foreground">{header.repository}</strong></span> : null}
              {header.model ? <span>Model: <code className="font-mono text-foreground">{header.model}</code></span> : null}
              <span>Source: {header.source_label}</span>
              {header.verdict_note ? <span className="text-warning">{header.verdict_note}</span> : null}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {header.verdict === "reset" ? (
              <Button
                size="sm"
                onClick={async () => {
                  if (await copyText(COMPACT_CMD)) {
                    setCopiedCmd(true);
                    setTimeout(() => setCopiedCmd(false), 1500);
                  }
                }}
              >
                {copiedCmd ? <Check size={12} /> : <Copy size={12} />}
                {copiedCmd ? "Copied /agent-spec-compact" : "Copy /agent-spec-compact"}
              </Button>
            ) : null}
            <Button
              size="sm"
              variant="outline"
              onClick={async () => {
                if (await copyText(debugSessionPrompt)) {
                  setCopiedPrompt(true);
                  setTimeout(() => setCopiedPrompt(false), 1500);
                }
              }}
            >
              {copiedPrompt ? <Check size={12} /> : <Copy size={12} />}
              {copiedPrompt ? "Copied prompt" : "Copy debug prompt"}
            </Button>
            <Link
              to={`/console?prompt=${encodeURIComponent(debugSessionPrompt)}`}
              className="inline-flex h-7 items-center justify-center gap-1.5 whitespace-nowrap rounded-md border border-border bg-transparent px-2.5 text-xs font-medium transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Debug in Console
            </Link>
          </div>
        </div>

        {/* KPI strip matching Cursor header */}
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
          <div className="rounded-md border border-border bg-background/60 px-3 py-2">
            <div className="text-[10px] uppercase tracking-wide text-muted-foreground">Context window</div>
            <div className="mt-0.5 text-sm font-semibold">
              <Num p={data.provenance}>{fmtTokens(header.context_limit)}</Num>
            </div>
          </div>
          <div className="rounded-md border border-border bg-background/60 px-3 py-2">
            <div className="text-[10px] uppercase tracking-wide text-muted-foreground">Tokens used</div>
            <div className="mt-0.5 text-sm font-semibold">
              <Num p={data.provenance}>{fmtTokens(header.tokens_used)}</Num>
            </div>
          </div>
          <div className="rounded-md border border-border bg-background/60 px-3 py-2">
            <div className="text-[10px] uppercase tracking-wide text-muted-foreground">% full</div>
            <div className="mt-0.5 text-sm font-semibold">
              <Num p={data.provenance}>{pctDisplay}</Num>
            </div>
          </div>
          <div className="rounded-md border border-border bg-background/60 px-3 py-2">
            <div className="text-[10px] uppercase tracking-wide text-muted-foreground">Fixed base</div>
            <div className="mt-0.5 text-sm font-semibold">
              <Num p={data.provenance}>{fmtTokens(header.fixed_tokens)}</Num>
            </div>
          </div>
          <div className="rounded-md border border-border bg-background/60 px-3 py-2">
            <div className="text-[10px] uppercase tracking-wide text-muted-foreground">Turns · growth</div>
            <div className="mt-0.5 text-sm font-semibold">
              <Num p={data.provenance}>{turns_chart.length}</Num>
              {budget?.growth ? (
                <span className="ml-1.5 text-xs font-normal text-muted-foreground">
                  (<Num p="measured">{budget.growth}</Num>× floor)
                </span>
              ) : null}
            </div>
          </div>
        </div>
      </Card>

      {/* Donut + Per-Turn Stacked Growth Chart */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <Card className="p-4 lg:col-span-5">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold">Context composition</h3>
              <p className="text-[11px] text-muted-foreground">Click a slice or category to filter the tree. Rules, Skills &amp; Subagents include Cursor built-ins and non-agent-spec items (see Impact for attribution).</p>
            </div>
            {focusCat ? (
              <Button size="sm" variant="ghost" className="h-6 text-[11px]" onClick={() => setFocusCat(null)}>
                Clear filter
              </Button>
            ) : null}
          </div>

          {pieData.length === 0 ? (
            <div className="py-8">
              <Empty title="No category breakdown" hint="Neither Cursor's prompt breakdown nor turn text was found." />
            </div>
          ) : (
            <div className="mt-2 grid grid-cols-1 items-center gap-3 sm:grid-cols-[150px_1fr]">
              <div className="relative h-44 w-full" role="region" aria-label="Context category pie chart">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={pieData}
                      dataKey="value"
                      nameKey="name"
                      innerRadius={44}
                      outerRadius={68}
                      paddingAngle={1.5}
                      onClick={(entry) => {
                        const cid = entry?.catId as string | undefined;
                        if (cid) {
                          setFocusCat((cur) => (cur === cid ? null : cid));
                          setExpanded((prev) => new Set(prev).add(cid));
                        }
                      }}
                    >
                      {pieData.map((entry) => (
                        <Cell
                          key={entry.catId}
                          fill={entry.color}
                          aria-label={`${entry.name}: ${entry.pct}%`}
                          opacity={focusCat && focusCat !== entry.catId ? 0.35 : 1}
                          className="cursor-pointer outline-none"
                        />
                      ))}
                    </Pie>
                    <Tooltip
                      formatter={(val: number, name: string) => [`${fmtTokens(val)} tokens`, name]}
                      contentStyle={{
                        backgroundColor: "hsl(var(--card))",
                        borderColor: "hsl(var(--border))",
                        borderRadius: "8px",
                        fontSize: "11px",
                        boxShadow: "0 8px 24px rgba(0, 0, 0, 0.35)",
                      }}
                    />
                  </PieChart>
                </ResponsiveContainer>
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
                  <span className="text-sm font-semibold">
                    <Num p={data.provenance}>{pctDisplay}</Num>
                  </span>
                  <span className="text-[10px] text-muted-foreground">full</span>
                </div>
              </div>

              <ul className="space-y-1 text-xs">
                {categories.map((c) => {
                  const color = CAT_COLORS.get(c.id) ?? "hsl(var(--primary))";
                  const active = focusCat === c.id;
                  return (
                    <li key={c.id}>
                      <button
                        type="button"
                        onClick={() => {
                          setFocusCat(active ? null : c.id);
                          setExpanded((prev) => new Set(prev).add(c.id));
                        }}
                        className={cn(
                          "flex w-full items-center justify-between gap-2 rounded px-1.5 py-1 text-left hover:bg-muted/70",
                          active && "bg-primary/10 ring-1 ring-inset ring-primary/30",
                          c.tokens === 0 && "text-muted-foreground",
                        )}
                      >
                        <span className="flex min-w-0 items-center gap-1.5">
                          <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: color }} />
                          <span className="leading-tight">{c.label}</span>
                        </span>
                        <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                          <Num p={c.provenance}>{fmtTokens(c.tokens)}</Num>{" "}
                          <span>(<Num p={c.provenance}>{c.pct_of_used}%</Num>)</span>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </Card>

        <Card className="p-4 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold">Per-turn context footprint</h3>
              <p className="text-[11px] text-muted-foreground">
                Prompt, Assistant, Tool Call Args &amp; Tool Outputs — click any turn bar to inspect
              </p>
            </div>
            <Badge tone="neutral" className="text-[10px]" data-figure-exempt>
              {data.turns_estimator === "cursor_tree" ? "Cursor tree tokens" : "Estimated (chars ÷ 4)"}
            </Badge>
          </div>

          {turns_chart.length === 0 ? (
            <div className="py-8">
              <Empty title="No turn timeline captured" hint="No conversation messages were found in Cursor's store, JSONL transcripts, or hook DB." />
            </div>
          ) : (
            <div className="mt-3 h-48 w-full" role="region" aria-label="Per-turn token breakdown bar chart">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={turns_chart}
                  margin={{ top: 6, right: 8, left: 0, bottom: 2 }}
                  onClick={(st) => {
                    const pt = st?.activePayload?.[0]?.payload as { turn?: number } | undefined;
                    if (typeof pt?.turn === "number") selectTurnAndFocus(pt.turn);
                  }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }} />
                  <YAxis
                    tick={{ fontSize: 10, fill: "hsl(var(--muted-foreground))" }}
                    tickFormatter={(v) => fmtTokens(Number(v))}
                    width={46}
                  />
                  <Tooltip
                    formatter={(val: number, name: string) => [`${fmtTokens(val)} tokens`, name]}
                    labelFormatter={(lbl, payload) => {
                      const row = payload?.[0]?.payload as { title?: string; cumulative_tokens?: number } | undefined;
                      return row ? `${lbl}: ${row.title} · Cumul. ${fmtTokens(row.cumulative_tokens)}` : String(lbl);
                    }}
                    contentStyle={{
                      backgroundColor: "hsl(var(--card))",
                      borderColor: "hsl(var(--border))",
                      borderRadius: "8px",
                      fontSize: "11px",
                      boxShadow: "0 8px 24px rgba(0, 0, 0, 0.35)",
                    }}
                  />
                  <Bar dataKey="prompt_tokens" stackId="t" name="Prompt" fill="hsl(var(--k-prompt))" />
                  <Bar dataKey="assistant_tokens" stackId="t" name="Assistant" fill="hsl(var(--k-response))" />
                  <Bar dataKey="tool_call_tokens" stackId="t" name="Tool args" fill="hsl(var(--k-tool))" />
                  <Bar dataKey="tool_result_tokens" stackId="t" name="Tool outputs" fill="hsl(var(--k-edit))" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>
      </div>

      {/* Main Workspace: Collapsible Tree + Turn Detail & AI Explanation Panel */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <Card className="p-4 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
            <div className="flex items-center gap-2" title="Category totals come from Cursor's full prompt breakdown; individual turn nodes reflect parsed turn deltas">
              <h3 className="text-sm font-semibold">Context tree</h3>
              <span className="text-[11px] text-muted-foreground">
                (<Num p={data.provenance}>{data.total_nodes}</Num> nodes)
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="outline"
                className="h-7 px-2 text-[11px]"
                onClick={() => setExpanded(collectExpandableIds(categories, false))}
              >
                <ChevronsUpDown size={12} />
                Expand all
              </Button>
              <Button
                size="sm"
                variant="outline"
                className="h-7 px-2 text-[11px]"
                onClick={() => setExpanded(new Set())}
              >
                <ChevronsDownUp size={12} />
                Collapse all
              </Button>
              <Button
                size="sm"
                variant={bloatOnly ? "default" : "outline"}
                className="h-7 px-2 text-[11px]"
                onClick={() => setBloatOnly((b) => !b)}
              >
                <AlertTriangle size={12} />
                Bloat only
              </Button>
              <Button
                size="sm"
                variant={sortLargest ? "default" : "outline"}
                className="h-7 px-2 text-[11px]"
                onClick={() => setSortLargest((s) => !s)}
              >
                {sortLargest ? "Sorted: largest first" : "Order: sequence"}
              </Button>
            </div>
          </div>

          <div className="mt-2.5 flex items-center gap-2">
            <div className="relative flex-1">
              <Search size={13} className="pointer-events-none absolute left-2.5 top-2 text-muted-foreground" />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter categories, rules, files, tool calls, or turn text…"
                aria-label="Filter context tree"
                className="h-7 w-full rounded-md border border-border bg-background pl-8 pr-3 text-xs outline-none focus:border-primary"
              />
            </div>
            {data.truncated && onRequestFullTree ? (
              <Button size="sm" variant="outline" className="h-7 text-[11px]" onClick={onRequestFullTree}>
                Load full tree
              </Button>
            ) : null}
          </div>

          {data.truncated ? (
            <p className="mt-2 rounded bg-warning/10 px-2.5 py-1.5 text-[11px] text-warning">
              Tree truncated cleanly at the server cap to keep UI responsive.
            </p>
          ) : null}

          <div className="mt-3 space-y-1">
            {visibleCategories.length === 0 ? (
              <Empty title="No matching context nodes" hint="Clear the search filter or turn off Bloat only." />
            ) : (
              visibleCategories.map((cat) => {
                const isOpen = searchQuery.trim().length > 0 || bloatOnly || expanded.has(cat.id);
                const kids = sortLargest
                  ? [...cat.children].sort((a, b) => b.tokens - a.tokens)
                  : cat.children;
                const filteredKids = kids.filter((k) => matchesSearch(k, searchQuery, bloatOnly));
                const color = CAT_COLORS.get(cat.id) ?? "hsl(var(--primary))";

                return (
                  <div key={cat.id} className="rounded-md border border-border/70 bg-background/40">
                    <div className="flex items-center gap-2 px-2.5 py-2 text-xs">
                      {filteredKids.length > 0 ? (
                        <button
                          type="button"
                          onClick={() => toggle(cat.id)}
                          aria-expanded={isOpen}
                          aria-label={isOpen ? `Collapse ${cat.label}` : `Expand ${cat.label}`}
                          className="flex h-5 w-5 shrink-0 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground"
                        >
                          {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                        </button>
                      ) : (
                        <span className="inline-block w-5 shrink-0" aria-hidden />
                      )}

                      <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: color }} />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-semibold text-foreground">{cat.label}</span>
                          <Badge tone="neutral" className="text-[10px] py-0">
                            {cat.fixed ? "Fixed" : "Variable"}
                          </Badge>
                          {cat.estimator === "workspace_scan" ? (
                            <Badge tone="neutral" className="text-[10px] py-0">
                              workspace scan
                            </Badge>
                          ) : null}
                          <BloatBadges flags={cat.bloat} />
                        </div>
                        <p className="text-[11px] text-muted-foreground">{cat.description}</p>
                      </div>

                      <div className="text-right font-mono text-xs">
                        <div className="font-semibold">
                          <Num p={cat.provenance}>{fmtTokens(cat.tokens)}</Num>
                        </div>
                        <div className="text-[10px] text-muted-foreground">
                          <Num p={cat.provenance}>{cat.pct_of_used}%</Num>
                        </div>
                      </div>
                    </div>

                    {isOpen && filteredKids.length > 0 ? (
                      <div className="border-t border-border/50 py-1">
                        {filteredKids.map((child) => (
                          <TreeBranch
                            key={child.id}
                            node={child}
                            depth={1}
                            parentTokens={Math.max(1, cat.tokens)}
                            prov={cat.provenance}
                            expanded={expanded}
                            onToggle={toggle}
                            selectedTurn={selectedTurn}
                            onSelectTurn={selectTurnAndFocus}
                            query={searchQuery}
                            bloatOnly={bloatOnly}
                            sortLargest={sortLargest}
                          />
                        ))}
                        {cat.truncated_children ? (
                          <div className="px-8 py-1 text-[11px] text-muted-foreground">
                            … <Num p={cat.provenance}>{cat.truncated_children}</Num> more items truncated
                          </div>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                );
              })
            )}
          </div>
        </Card>

        {/* Turn Detail & AI View Drawer */}
        <Card className="h-fit p-4 lg:sticky lg:top-4 lg:col-span-5">
          <div className="flex items-center justify-between gap-2 border-b border-border pb-3">
            <div>
              <h3 className="text-sm font-semibold">Turn inspector</h3>
              <p className="text-[11px] text-muted-foreground">
                Instant deterministic breakdown + optional local Ollama explanation
              </p>
            </div>
            {activeTurnNode ? (
              <div className="flex flex-wrap items-center gap-1.5">
                <Link
                  to={`/console?prompt=${encodeURIComponent(debugSessionPrompt)}`}
                  className="inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-transparent px-2.5 text-xs font-medium transition-colors hover:bg-muted"
                >
                  <Terminal size={12} />
                  Ask in Console
                </Link>
                <Button
                  size="sm"
                  disabled={aiLoading}
                  onClick={() => runAiExplain(activeTurnNode.turn!)}
                >
                  <Sparkles size={12} />
                  {aiLoading ? "Explaining…" : "Explain with AI"}
                </Button>
              </div>
            ) : null}
          </div>

          {!activeTurnNode ? (
            <div className="py-8">
              <Empty
                title="Select a Turn to inspect"
                hint="Click any bar in the per-turn chart, or a turn's Inspect button in the context tree."
              />
            </div>
          ) : (
            <div className="mt-3 space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div data-figure-exempt className="font-semibold text-foreground">{activeTurnNode.label}</div>
                <div className="flex items-center gap-1.5">
                  <Prov p="estimated" />
                  <BloatBadges flags={activeTurnNode.bloat} />
                </div>
              </div>

              {activeTurnNode.preview ? (
                <p data-figure-exempt className="rounded border border-border bg-muted/40 p-2 text-[11px] leading-relaxed text-foreground">
                  {activeTurnNode.preview}
                </p>
              ) : null}

              {(activeTurnNode.children?.length ?? 0) > 0 ? (
                <div>
                  <div className="mb-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                    Turn breakdown (<Num p={data.provenance}>{activeTurnNode.children!.length}</Num> items)
                  </div>
                  <ul tabIndex={0} aria-label="Turn breakdown" className="max-h-48 space-y-1 overflow-auto pr-1">
                    {activeTurnNode.children!.slice(0, 20).map((ch) => (
                      <li key={ch.id} className="rounded border border-border/60 bg-background/60 px-2 py-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="flex min-w-0 items-center gap-1.5">
                            {kindIcon(ch.kind)}
                            <span data-figure-exempt className="truncate font-medium text-foreground">{ch.label}</span>
                          </span>
                          <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
                            <Num p={data.provenance}>{fmtTokens(ch.tokens)}</Num>
                          </span>
                        </div>
                        {ch.preview ? (
                          <p data-figure-exempt className="mt-1 line-clamp-2 text-[11px] text-muted-foreground">
                            {ch.preview}
                          </p>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <div className="grid grid-cols-2 gap-2">
                <div className="rounded border border-border px-2.5 py-1.5">
                  <div className="text-[10px] text-muted-foreground">Prompt / Assistant</div>
                  <div className="font-mono font-medium">
                    <Num p="estimated">{fmtTokens(activeTurnNode.prompt_tokens ?? 0)}</Num> /{" "}
                    <Num p="estimated">{fmtTokens(activeTurnNode.assistant_tokens ?? 0)}</Num>
                  </div>
                </div>
                <div className="rounded border border-border px-2.5 py-1.5">
                  <div className="text-[10px] text-muted-foreground">Tool Args / Outputs</div>
                  <div className="font-mono font-medium">
                    <Num p="estimated">{fmtTokens(activeTurnNode.tool_call_tokens ?? 0)}</Num> /{" "}
                    <Num p="estimated">{fmtTokens(activeTurnNode.tool_result_tokens ?? 0)}</Num>
                  </div>
                </div>
                <div className="rounded border border-border px-2.5 py-1.5">
                  <div className="text-[10px] text-muted-foreground">Tool result share</div>
                  <div className="font-mono font-medium">
                    <Num p="estimated">{diag?.result_share_pct ?? 0}%</Num>
                  </div>
                </div>
                <div className="rounded border border-border px-2.5 py-1.5">
                  <div className="text-[10px] text-muted-foreground">Re-sent Multiplier</div>
                  <div className="font-mono font-medium">
                    ×<Num p="estimated">{diag?.resend_multiplier ?? 1}</Num> turns
                  </div>
                </div>
              </div>

              {diag?.top_offenders && diag.top_offenders.length > 0 ? (
                <div>
                  <div className="mb-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                    Top Token Drivers
                  </div>
                  <ul className="space-y-1">
                    {diag.top_offenders.map((off, idx) => (
                      <li
                        key={`${off.kind}-${idx}`}
                        className="flex items-center justify-between gap-2 rounded bg-muted/40 px-2 py-1"
                      >
                        <span data-figure-exempt className="truncate">{off.label}</span>
                        <span className="shrink-0 font-mono text-[11px] font-medium">
                          <Num p="estimated">{fmtTokens(off.tokens)}</Num>
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {diag?.recommendations && diag.recommendations.length > 0 ? (
                <div>
                  <div className="mb-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                    Actionable Guidance
                  </div>
                  <ul data-provenance="estimated" className="list-disc space-y-1 pl-4 text-[11px] text-muted-foreground">
                    {diag.recommendations.map((rec, i) => (
                      <li key={i}>{rec}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {aiError ? (
                <p className="rounded border border-danger/30 bg-danger/10 p-2 text-[11px] text-danger">{aiError}</p>
              ) : null}

              {aiResult ? (
                <div className="space-y-2 rounded-md border border-primary/30 bg-primary/5 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 font-semibold text-foreground">
                      <Sparkles size={12} className="text-primary" />
                      {aiResult.mode === "ollama" ? "Local AI explanation" : "Ollama unavailable: rule-based explanation"}
                    </span>
                    <div className="flex items-center gap-1.5">
                      {aiResult.model ? <code className="font-mono text-[10px] text-muted-foreground">{aiResult.model}</code> : null}
                      <Prov p="ai_judged" />
                    </div>
                  </div>
                  {aiResult.explanation ? (
                    <div data-provenance="ai_judged" className="whitespace-pre-wrap text-[11px] leading-relaxed text-foreground">
                      {aiResult.explanation}
                    </div>
                  ) : (
                    <div className="space-y-1.5 text-[11px] text-muted-foreground">
                      <p data-figure-exempt>
                        {aiResult.error
                          ? `Local model error (${aiResult.error}).`
                          : "Start Ollama locally or send this exact prompt to the Agent Console / Cursor:"}
                      </p>
                      <pre className="whitespace-pre-wrap rounded border border-border bg-background p-2 font-mono text-[10px] text-foreground">
                        {aiResult.fallback_prompt}
                      </pre>
                    </div>
                  )}
                </div>
              ) : null}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
