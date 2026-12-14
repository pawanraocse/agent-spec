import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle, Bot, ChevronDown, ChevronRight, Copy, Download, FileText, FolderOpen, LayoutGrid, List,
  MessageSquare, Pencil, Search, ShieldAlert, Sparkles, Terminal, Wrench, X,
} from "lucide-react";
import { apiGet } from "../api/client";
import { harnessOff, originLabel, useConversations, useRequests, type Conversation } from "../api/traces";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Card } from "../components/ui/card";
import { Num } from "../components/Num";
import { cn, copyText, fmtMs, fmtTokens, relTime, pl } from "../lib/utils";
import { SavingsChip } from "./SkillSavings";
import { ContextChip } from "./ContextMeter";
import { TranscriptSources } from "./TranscriptSources";
import { Skeleton } from "../components/ui/skeleton";

const SOURCE_LABEL: Record<string, string> = { hook: "Cursor", cursor_store: "Cursor history", run: "Workflow run", demo_seed: "Demo seed" };

type CursorSessionItem = {
  composerId: string;
  workspaceId: string | null;
  name: string;
  createdAt: number | null;
  lastUpdatedAt: number | null;
  relativeTime: string;
  isSubagent: boolean;
  subagentTypeName: string;
  tokens: number;
  linesAdded: number;
  linesRemoved: number;
};

type CursorWorkspace = {
  id: string;
  name: string;
  path: string;
  session_count: number;
  sessions: CursorSessionItem[];
};

type CursorWorkspacesResponse = {
  workspaces: CursorWorkspace[];
  total_sessions: number;
  current_workspace?: string;
};

type CursorSessionDetail = {
  composerId: string;
  name: string;
  relativeTime: string;
  contextTokensUsed: number;
  contextTokenLimit: number;
  contextUsagePercent: number;
  subagents: { id: string; type: string; name: string; status: string; prompt: string; response: string }[];
  tools: { case: string; status: string; path: string }[];
  messages: { role: "user" | "assistant"; text: string; turn: number }[];
  messageCount: number;
};

function base(path?: string | null) {
  return path ? path.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || path : "—";
}

function title(c: Conversation) {
  return (c.name || c.first_prompt || "(untitled chat)").replace(/\s+/g, " ");
}

/** Project → Sessions: every Cursor chat, expandable to its requests; a request opens its trace. */
export function ConversationList() {
  const [scope, setScope] = useState<"project" | "workspaces">("project");
  const [q, setQ] = useState("");
  const [source, setSource] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [selectedWs, setSelectedWs] = useState("");
  const [showSubagents, setShowSubagents] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  // Memory map is the default: each chat is a tile, and a click loads its turns in the side panel.
  const [view, setView] = useState<"map" | "list">("map");
  const [selectedChat, setSelectedChat] = useState<string | null>(null);
  const [archived, setArchived] = useState<"" | "all" | "only">("");
  const { data, isLoading, error } = useConversations(
    source === "cli"
      ? { q, workspace, origin: "cli", archived: archived || undefined }
      : { q, source, workspace, archived: archived || undefined },
  );
  const wsQuery = useQuery({
    queryKey: ["cursor-workspaces"],
    queryFn: () => apiGet<CursorWorkspacesResponse>("/api/cursor/workspaces"),
    enabled: scope === "workspaces" || (data?.total === 0 && !isLoading),
  });
  const rows = data?.conversations ?? [];
  const totals = useMemo(() => rows.reduce((a, c) => ({ requests: a.requests + c.requests, tools: a.tools + c.tool_count, subs: a.subs + c.subagent_count }), { requests: 0, tools: 0, subs: 0 }), [rows]);

  const workspaces = wsQuery.data?.workspaces ?? [];
  const wsLabel = useMemo(() => {
    const counts = new Map<string, number>();
    for (const w of workspaces) counts.set(w.name, (counts.get(w.name) ?? 0) + 1);
    const labels = new Map<string, string>();
    const dupes = new Map<string, typeof workspaces>();
    for (const w of workspaces) {
      if ((counts.get(w.name) ?? 0) > 1) {
        const parts = (w.path || "").replace(/[\\/]+$/, "").split(/[\\/]/).filter(Boolean);
        const hint = parts.length >= 2 ? parts[parts.length - 2] : w.id.slice(0, 6);
        const label = `${w.name} · ${hint}`;
        labels.set(w.id, label);
        dupes.set(label, [...(dupes.get(label) ?? []), w]);
      } else {
        labels.set(w.id, w.name);
      }
    }
    // If parent folder names also collide (e.g. two clones in .../personal/agent-spec), disambiguate with id.
    for (const [label, group] of dupes) {
      if (group.length <= 1) continue;
      for (const w of group) {
        const parts = (w.path || "").replace(/[\\/]+$/, "").split(/[\\/]/).filter(Boolean);
        const rootHint = parts.length >= 3 ? parts[0] : "";
        labels.set(w.id, rootHint ? `${label} (${rootHint} · ${w.id.slice(0, 6)})` : `${label} (${w.id.slice(0, 6)})`);
      }
    }
    return labels;
  }, [workspaces]);
  const flatWorkspaceSessions = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const out: { ws: CursorWorkspace; s: CursorSessionItem }[] = [];
    for (const ws of workspaces) {
      if (selectedWs && ws.id !== selectedWs) continue;
      for (const s of ws.sessions || []) {
        if (!showSubagents && s.isSubagent) continue;
        if (needle) {
          const hay = `${ws.name} ${ws.path} ${s.name} ${s.composerId}`.toLowerCase();
          if (!hay.includes(needle)) continue;
        }
        out.push({ ws, s });
      }
    }
    out.sort((a, b) => (b.s.lastUpdatedAt || 0) - (a.s.lastUpdatedAt || 0));
    return out;
  }, [workspaces, selectedWs, showSubagents, q]);

  const wsSessionsCount = useMemo(
    () => workspaces.reduce((sum, w) => sum + (w.sessions || []).filter((s) => showSubagents || !s.isSubagent).length, 0),
    [workspaces, showSubagents],
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-foreground">Cursor chats</h1>
          <p className="text-xs text-muted-foreground">
            Every chat Cursor recorded — live hook traces, this project, and all Cursor workspaces on this machine. Expand any chat to inspect each prompt and dig deeper.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="inline-flex rounded-lg border border-border bg-card p-0.5 text-xs" role="tablist" aria-label="Chat scope">
            <button
              type="button"
              role="tab"
              aria-selected={scope === "project"}
              onClick={() => { setScope("project"); setOpen(null); }}
              className={cn("rounded-md px-2.5 py-1 font-medium transition-colors", scope === "project" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}
            >
              This project{data ? <> (<Num p="measured">{data.total}</Num>)</> : null}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={scope === "workspaces"}
              onClick={() => { setScope("workspaces"); setOpen(null); }}
              className={cn("inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors", scope === "workspaces" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}
            >
              <FolderOpen size={12} />
              All Cursor workspaces{wsQuery.data ? <> (<Num p="measured">{workspaces.length}</Num>)</> : null}
            </button>
          </div>
          {scope === "project" ? (
            <p className="text-xs text-muted-foreground tabular-nums">
              <Num p="measured">{data?.total ?? 0}</Num> chats · <Num p="measured">{totals.requests}</Num> requests · <Num p="measured">{totals.tools}</Num> tool calls · <Num p="measured">{totals.subs}</Num> subagents
            </p>
          ) : (
            <p className="text-xs text-muted-foreground tabular-nums">
              <Num p="measured">{workspaces.length}</Num> workspaces · <Num p="measured">{wsSessionsCount}</Num> chats
            </p>
          )}
        </div>
      </div>

      {scope === "project" ? (
        <div className="flex justify-end">
          <div className="inline-flex rounded-lg border border-border bg-card p-0.5 text-xs" role="group" aria-label="Chat view">
            <button type="button" aria-pressed={view === "map"} onClick={() => setView("map")}
              className={cn("inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors", view === "map" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}>
              <LayoutGrid size={12} />Memory map
            </button>
            <button type="button" aria-pressed={view === "list"} onClick={() => setView("list")}
              className={cn("inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors", view === "list" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}>
              <List size={12} />List
            </button>
          </div>
        </div>
      ) : null}
      {scope === "project" ? <TranscriptSources /> : null}

      <div className="flex flex-wrap items-center gap-2">
        <label className="relative w-72">
          <Search size={14} className="absolute left-3 top-2.5 text-muted-foreground" />
          <input
            aria-label="Search chats"
            className="w-full rounded-lg border border-border bg-card py-1.5 pl-9 pr-3 text-xs text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none"
            placeholder={scope === "workspaces" ? "Search workspaces, chat names, ids" : "Search chat names, prompts, ids"}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        {scope === "project" ? (
          <>
            <select aria-label="Source" value={source} onChange={(e) => setSource(e.target.value)} className="rounded-lg border border-border bg-card px-2 py-1.5 text-xs">
              <option value="">All sources</option>
              <option value="hook">Cursor (live hooks)</option>
              <option value="cursor_store">Cursor history</option>
              <option value="cli">CLI runs (hidden by default)</option>
            </select>
            <select aria-label="Archived" value={archived} onChange={(e) => setArchived(e.target.value as "" | "all" | "only")} className="rounded-lg border border-border bg-card px-2 py-1.5 text-xs">
              <option value="">Hide archived{data?.archived_sessions ? ` (${data.archived_sessions})` : ""}</option>
              <option value="all">Show archived too</option>
              <option value="only">Archived only</option>
            </select>
            <select aria-label="Workspace" value={workspace} onChange={(e) => setWorkspace(e.target.value)} className="rounded-lg border border-border bg-card px-2 py-1.5 text-xs">
              <option value="">All workspaces</option>
              {(data?.facets.workspaces ?? []).map((w) => <option key={w} value={w}>{base(w)}</option>)}
            </select>
          </>
        ) : (
          <>
            <select aria-label="Cursor workspace" value={selectedWs} onChange={(e) => setSelectedWs(e.target.value)} className="rounded-lg border border-border bg-card px-2 py-1.5 text-xs">
              <option value="">All Cursor workspaces ({workspaces.length})</option>
              {workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {wsLabel.get(w.id) ?? w.name} ({(w.sessions || []).filter((s) => showSubagents || !s.isSubagent).length})
                </option>
              ))}
            </select>
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs text-muted-foreground hover:text-foreground">
              <input type="checkbox" checked={showSubagents} onChange={(e) => setShowSubagents(e.target.checked)} className="accent-primary" />
              Include subagent sessions
            </label>
          </>
        )}
      </div>

      {scope === "workspaces" && workspaces.length > 0 ? (
        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            onClick={() => setSelectedWs("")}
            className={cn("rounded-md border px-2.5 py-1 text-xs transition-colors", !selectedWs ? "border-primary bg-primary/10 text-primary font-medium" : "border-border bg-card text-muted-foreground hover:text-foreground")}
          >
            All (<Num p="measured">{wsSessionsCount}</Num>)
          </button>
          {workspaces.slice(0, 10).map((w) => {
            const count = (w.sessions || []).filter((s) => showSubagents || !s.isSubagent).length;
            if (!count) return null;
            return (
              <button
                key={w.id}
                type="button"
                title={w.path || w.name}
                onClick={() => setSelectedWs(selectedWs === w.id ? "" : w.id)}
                className={cn("rounded-md border px-2.5 py-1 text-xs transition-colors", selectedWs === w.id ? "border-primary bg-primary/10 text-primary font-medium" : "border-border bg-card text-muted-foreground hover:text-foreground")}
              >
                {wsLabel.get(w.id) ?? w.name} <span className="text-muted-foreground">(<Num p="measured">{count}</Num>)</span>
              </button>
            );
          })}
        </div>
      ) : null}

      {scope === "project" && view === "map" ? (
        <MemoryMap rows={rows} isLoading={isLoading} error={error} selected={selectedChat}
          onSelect={(id) => setSelectedChat(selectedChat === id ? null : id)} onClose={() => setSelectedChat(null)} />
      ) : scope === "project" ? (
        <Card className="divide-y divide-border text-sm">
          {isLoading ? (
            <Skeleton lines={8} label="Loading chats" />
          ) : error ? (
            <div className="p-6 text-center text-xs text-danger">Could not load chats: {String((error as Error).message || error)}</div>
          ) : rows.length === 0 ? (
            <div className="space-y-3 p-6 text-center text-xs text-muted-foreground">
              <p>
                No chats match for this project folder yet. Live chats use the hooks (<code>install.sh --register</code>).
              </p>
              {wsSessionsCount > 0 ? (
                <div>
                  <Button size="sm" variant="outline" onClick={() => setScope("workspaces")}>
                    <FolderOpen size={13} />
                    Browse <Num p="measured">{wsSessionsCount}</Num> chats across <Num p="measured">{workspaces.length}</Num> Cursor workspaces
                  </Button>
                </div>
              ) : null}
            </div>
          ) : (
            rows.map((c) => <Row key={c.session_id} c={c} open={open === c.session_id} onToggle={() => setOpen(open === c.session_id ? null : c.session_id)} />)
          )}
        </Card>
      ) : (
        <Card className="divide-y divide-border text-sm">
          {wsQuery.isLoading ? (
            <Skeleton lines={8} label="Loading Cursor workspaces and conversations" />
          ) : wsQuery.isError ? (
            <div className="p-6 text-center text-xs text-danger">Could not load Cursor workspaces: {String((wsQuery.error as Error).message || wsQuery.error)}</div>
          ) : flatWorkspaceSessions.length === 0 ? (
            <div className="p-6 text-center text-xs text-muted-foreground">
              No Cursor workspace conversations match the current filter.
            </div>
          ) : (
            flatWorkspaceSessions.slice(0, 200).map(({ ws, s }) => (
              <WorkspaceSessionRow
                label={wsLabel.get(ws.id)}
                key={s.composerId}
                ws={ws}
                s={s}
                open={open === s.composerId}
                onToggle={() => setOpen(open === s.composerId ? null : s.composerId)}
              />
            ))
          )}
        </Card>
      )}
    </div>
  );
}

function WorkspaceSessionRow({ ws, s, open, onToggle, label }: { label?: string; ws: CursorWorkspace; s: CursorSessionItem; open: boolean; onToggle: () => void }) {
  return (
    <div>
      <button type="button" onClick={onToggle} aria-expanded={open} className={cn("flex w-full items-start gap-3 p-3 text-left transition-colors hover:bg-muted/50", open && "bg-muted/40")}>
        {open ? <ChevronDown size={14} className="mt-0.5 shrink-0" /> : <ChevronRight size={14} className="mt-0.5 shrink-0" />}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="line-clamp-1 text-xs font-medium text-foreground">{s.name || "(untitled chat)"}</span>
            {s.isSubagent ? <Badge tone="neutral">{s.subagentTypeName || "subagent"}</Badge> : null}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-muted-foreground">
            <span>{s.relativeTime}</span>
            <span className="font-medium text-foreground/80" title={ws.path}>{label ?? ws.name}</span>
            {s.tokens > 0 ? <span><Num p="measured">{fmtTokens(s.tokens)}</Num> ctx tokens</span> : null}
            {(s.linesAdded > 0 || s.linesRemoved > 0) ? (
              <span>+<Num p="measured">{s.linesAdded}</Num> / −<Num p="measured">{s.linesRemoved}</Num> lines</span>
            ) : null}
            <span className="ml-auto font-mono text-[10px]">{s.composerId.slice(0, 8)}</span>
          </div>
        </div>
      </button>
      {open ? <WorkspaceSessionDetail ws={ws} s={s} /> : null}
    </div>
  );
}

function WorkspaceSessionDetail({ ws, s }: { ws: CursorWorkspace; s: CursorSessionItem }) {
  const navigate = useNavigate();
  const [copied, setCopied] = useState(false);
  const detail = useQuery({
    queryKey: ["cursor-session", s.composerId],
    queryFn: () => apiGet<CursorSessionDetail>(`/api/cursor/session/${encodeURIComponent(s.composerId)}`),
  });
  const d = detail.data;
  const turns = useMemo(() => {
    const byTurn = new Map<number, { turn: number; user: string[]; assistant: string[] }>();
    for (const m of d?.messages ?? []) {
      const t = m.turn || 1;
      const cur = byTurn.get(t) ?? { turn: t, user: [], assistant: [] };
      if (m.role === "user") cur.user.push(m.text);
      else cur.assistant.push(m.text);
      byTurn.set(t, cur);
    }
    return Array.from(byTurn.values()).sort((a, b) => a.turn - b.turn);
  }, [d]);
  const review = `/agent-spec-session-review ${s.composerId}`;

  return (
    <div className="space-y-3 border-t border-border/60 bg-muted/20 px-9 py-3">
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
        <span className="font-mono">{s.composerId}</span>
        {ws.path ? <span className="truncate font-mono">· {ws.path}</span> : null}
        {d && d.tools.length > 0 ? <span>· <Num p="measured">{d.tools.length}</Num> tools</span> : null}
        {d && d.subagents.length > 0 ? <span>· <Num p="measured">{d.subagents.length}</Num> subagents</span> : null}
        <span className="ml-auto flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={async () => { if (await copyText(review)) { setCopied(true); setTimeout(() => setCopied(false), 1500); } }}>
            <Copy size={12} />{copied ? "Copied" : "Copy review prompt"}
          </Button>
          <Button size="sm" onClick={() => navigate(`/chats/${encodeURIComponent(s.composerId)}`)}>
            <FileText size={12} />Context Explorer
          </Button>
        </span>
      </div>
      {detail.isLoading ? (
        <Skeleton lines={4} label="Loading prompts and turns" className="p-0" />
      ) : detail.isError ? (
        <p className="text-xs text-danger">Could not load conversation turns.</p>
      ) : turns.length === 0 ? (
        <p className="text-xs text-muted-foreground">No prompt messages stored for this session; open Context Explorer to inspect its context tree.</p>
      ) : (
        <ol className="space-y-2">
          {turns.map((t) => {
            const promptText = t.user.join("\n").trim();
            const replyText = t.assistant.join("\n\n").trim();
            const askPrompt = promptText
              ? `Analyze turn #${t.turn} from Cursor session ${s.composerId} (${ws.name}): "${promptText.slice(0, 300)}". What happened and how could context or tool usage improve?`
              : `Inspect turn #${t.turn} of Cursor session ${s.composerId}.`;
            return (
              <li key={t.turn} className="rounded-lg border border-border bg-card p-3 text-xs space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 font-mono text-[11px] font-medium text-muted-foreground">
                    <MessageSquare size={11} className="text-primary" />
                    <span>Turn #<Num p="measured">{t.turn}</Num></span>
                  </span>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-6 px-2 text-[11px]"
                      onClick={() => navigate(`/chats/${encodeURIComponent(s.composerId)}?tab=context&turn=${t.turn}`)}
                    >
                      <Sparkles size={11} />Inspect turn
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-6 px-2 text-[11px]"
                      onClick={() => navigate(`/console?prompt=${encodeURIComponent(askPrompt)}`)}
                    >
                      <Terminal size={11} />Ask in Console
                    </Button>
                  </div>
                </div>
                {promptText ? (
                  <p data-figure-exempt className="whitespace-pre-wrap rounded border border-border/70 bg-background/70 p-2 text-xs text-foreground line-clamp-4">
                    {promptText}
                  </p>
                ) : null}
                {replyText ? (
                  <p data-figure-exempt className="line-clamp-3 text-[11px] text-muted-foreground">
                    {replyText}
                  </p>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

function Row({ c, open, onToggle }: { c: Conversation; open: boolean; onToggle: () => void }) {
  return (
    <div>
      <button type="button" onClick={onToggle} aria-expanded={open} className={cn("flex w-full items-start gap-3 p-3 text-left transition-colors hover:bg-muted/50", open && "bg-muted/40")}>
        {open ? <ChevronDown size={14} className="mt-0.5 shrink-0" /> : <ChevronRight size={14} className="mt-0.5 shrink-0" />}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            {c.running ? <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-primary" title="A request is still running" /> : null}
            <span className="line-clamp-1 text-xs font-medium text-foreground">{title(c)}</span>
            {c.reviewed ? <Badge tone="success">reviewed</Badge> : null}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-muted-foreground">
            <time dateTime={c.end ?? undefined}>{relTime(c.end || c.start)}</time>
            <span>{base(c.workspace)}</span>
            <span><Num p="measured">{c.requests}</Num> {pl(c.requests, "request")}</span>
            <span className="inline-flex items-center gap-0.5"><Wrench size={10} /><Num p="measured">{c.tool_count}</Num></span>
            {c.subagent_count ? <span className="inline-flex items-center gap-0.5 text-k-subagent"><Bot size={10} /><Num p="measured">{c.subagent_count}</Num></span> : null}
            {c.edit_count ? <span className="inline-flex items-center gap-0.5"><Pencil size={10} /><Num p="measured">{c.edit_count}</Num></span> : null}
            {c.guard_count ? <span className="inline-flex items-center gap-0.5 text-k-guard"><ShieldAlert size={10} /><Num p="measured">{c.guard_count}</Num></span> : null}
            {c.error_count ? <span className="inline-flex items-center gap-0.5 text-danger"><AlertTriangle size={10} /><Num p="measured">{c.error_count}</Num></span> : null}
            <span><Num p={c.provenance}>{fmtMs(c.duration_ms)}</Num></span>
            {c.savings ? <SavingsChip kept={c.savings.kept_out} resend={c.savings.resend_avoided} raw={c.savings.raw_code.active} /> : null}
            {c.context?.budget ? <ContextChip b={c.context.budget} /> : null}
            {c.skills.slice(0, 3).map((s) => <Badge key={s} tone="accent" className="normal-case">{s.replace(/^agent-spec-/, "")}</Badge>)}
            <span className={cn("ml-auto", harnessOff(c) && "text-warning")}>{originLabel(c) ?? c.sources.map((s) => SOURCE_LABEL[s] ?? s).join(" + ")}</span>
          </div>
        </div>
      </button>
      {open ? <Detail c={c} /> : null}
    </div>
  );
}

// Tile span follows how much happened in the chat: busy chats get more room on the map.
const TILE_SPAN = { xl: "col-span-2 row-span-2", wide: "col-span-2", base: "" } as const;

function tileSpan(c: Conversation): keyof typeof TILE_SPAN {
  if (c.requests >= 20) return "xl";
  if (c.requests >= 6) return "wide";
  return "base";
}

/** Sessions as a memory map: one tile per chat, the fill bar is context used. Click loads its turns beside the map. */
function MemoryMap({ rows, isLoading, error, selected, onSelect, onClose }: {
  rows: Conversation[]; isLoading: boolean; error: unknown; selected: string | null;
  onSelect: (id: string) => void; onClose: () => void;
}) {
  if (isLoading) return <Card><Skeleton lines={6} label="Loading chats" /></Card>;
  if (error) return <Card className="p-6 text-center text-xs text-danger">Could not load chats: {String((error as Error).message || error)}</Card>;
  if (rows.length === 0) {
    return <Card className="p-6 text-center text-xs text-muted-foreground">No chats match these filters.</Card>;
  }
  const chosen = rows.find((c) => c.session_id === selected) ?? null;
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(24rem,32rem)] xl:items-start">
      <div className="grid auto-rows-[7.5rem] grid-flow-dense grid-cols-2 gap-2 sm:grid-cols-3 2xl:grid-cols-4">
        {rows.map((c) => {
          const pct = c.context?.budget?.percent ?? null;
          const isSel = c.session_id === selected;
          return (
            <button
              key={c.session_id}
              type="button"
              aria-pressed={isSel}
              title={`${title(c)}${pct != null ? ` · context ${Math.round(pct)}%` : ""}`}
              onClick={() => onSelect(c.session_id)}
              className={cn(
                "group flex min-w-0 flex-col justify-between overflow-hidden rounded-xl border bg-card p-3 text-left transition-all hover:border-primary/60 hover:shadow-sm",
                TILE_SPAN[tileSpan(c)],
                isSel ? "border-primary ring-2 ring-primary/30" : "border-border",
              )}
            >
              <div className="min-w-0 space-y-1">
                <div className="flex items-center gap-1.5">
                  {c.running ? <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-primary" title="A request is still running" /> : null}
                  {c.reviewed ? <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-success" title="Reviewed" /> : null}
                  <span className="line-clamp-2 text-xs font-medium leading-snug text-foreground">{title(c)}</span>
                </div>
                <div className="truncate text-[10px] text-muted-foreground">{base(c.workspace)} · <span data-provenance="measured">{relTime(c.end || c.start)}</span></div>
              </div>
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-[10px] tabular-nums text-muted-foreground">
                  <span><Num p="measured">{c.requests}</Num> {pl(c.requests, "request")}</span>
                  <span><Num p="measured">{c.tool_count}</Num> tools</span>
                </div>
                <div className="h-1 w-full overflow-hidden rounded-full bg-muted" aria-hidden>
                  {pct != null ? <div className="h-full bg-primary/70" style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} /> : null}
                </div>
              </div>
            </button>
          );
        })}
      </div>
      <aside className="xl:sticky xl:top-4 xl:max-h-[calc(100vh-7rem)] xl:overflow-y-auto rounded-xl border border-border bg-card">
        {chosen ? (
          <>
            <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
              <span className="line-clamp-1 text-xs font-medium text-foreground">{title(chosen)}</span>
              <Button size="sm" variant="ghost" aria-label="Close chat" onClick={onClose}><X size={12} /></Button>
            </div>
            <Detail key={chosen.session_id} c={chosen} />
          </>
        ) : (
          <p className="p-6 text-center text-xs text-muted-foreground">Pick a chat on the map to load its turns here.</p>
        )}
      </aside>
    </div>
  );
}

function Detail({ c }: { c: Conversation }) {
  const navigate = useNavigate();
  const { data, isLoading } = useRequests({ session: c.session_id }, 500);
  const [copied, setCopied] = useState(false);
  const reqs = [...(data?.requests ?? [])].sort((a, b) => (a.start || "").localeCompare(b.start || ""));
  const review = `/agent-spec-session-review ${c.session_id}`;
  const [exporting, setExporting] = useState(false);
  const [exportNote, setExportNote] = useState("");
  // P3-011: download the sealed export; the server already verified its chain.
  const exportAudit = async (sid: string) => {
    setExporting(true);
    try {
      const res = await apiGet<{ jsonl: string; filename: string; verify: { ok: boolean } }>(`/api/audit-export?session=${encodeURIComponent(sid)}`);
      const url = URL.createObjectURL(new Blob([res.jsonl], { type: "application/x-ndjson" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename;
      a.click();
      URL.revokeObjectURL(url);
      setExportNote(res.verify.ok ? "Exported, chain verified" : "Exported, chain FAILED");
    } catch {
      setExportNote("Export failed");
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-3 border-t border-border/60 bg-muted/20 px-9 py-3">
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
        <span className="font-mono">{c.session_id}</span>
        {c.models.length ? <span>· {c.models.join(", ")}</span> : null}
        <span className="ml-auto flex gap-2">
          <Button size="sm" variant="outline" onClick={async () => { if (await copyText(review)) { setCopied(true); setTimeout(() => setCopied(false), 1500); } }} title="Paste into Cursor to have the agent grade this chat">
            <Copy size={12} />{copied ? "Copied" : "Copy review prompt"}
          </Button>
          <Button size="sm" variant="outline" disabled={exporting} onClick={() => exportAudit(c.session_id)}
            title="Hash-chained JSONL of every request, tool action and risk decision; verify with agent-spec-platform.py audit --verify">
            <Download size={12} />{exporting ? "Exporting…" : exportNote || "Export audit"}
          </Button>
          <Button size="sm" variant="outline" onClick={() => navigate(`/chats/${encodeURIComponent(c.session_id)}`)}>
            <FileText size={12} />Context Explorer
          </Button>
        </span>
      </div>
      {isLoading ? <Skeleton lines={4} label="Loading requests" className="p-0" /> : (
        <ol className="space-y-1">
          {reqs.map((t, i) => {
            const askPrompt = t.prompt
              ? `Dig deeper into request ${t.trace_id} (session ${c.session_id}): "${t.prompt.replace(/\s+/g, " ").slice(0, 260)}". Inspect tool calls, context usage, and what could be improved.`
              : `Inspect trace ${t.trace_id} in session ${c.session_id}.`;
            return (
              <li key={t.trace_id} className="flex items-center gap-1 rounded-md hover:bg-card">
                <button type="button" onClick={() => navigate(`/requests/${encodeURIComponent(t.trace_id)}`)} className="flex min-w-0 flex-1 items-center gap-3 px-2 py-1.5 text-left text-xs" title="Open this request's trace: graph, waterfall, responses, replay">
                  <span className="w-6 shrink-0 text-right tabular-nums text-muted-foreground">{i + 1}</span>
                  <span className={cn("h-2 w-2 shrink-0 rounded-full", t.status === "running" ? "animate-pulse bg-primary" : t.error_count ? "bg-danger" : "bg-success")} />
                  <span className="line-clamp-1 flex-1">{(t.prompt || "(prompt not captured)").replace(/\s+/g, " ")}</span>
                  <span className="shrink-0 tabular-nums text-[10px] text-muted-foreground">
                    <Num p="measured">{t.tool_count}</Num> tools{t.subagent_count ? <> · <Num p="measured">{t.subagent_count}</Num> sub</> : null} · <Num p={t.provenance}>{fmtMs(t.duration_ms)}</Num>
                  </span>
                </button>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-6 shrink-0 px-2 text-[10px]"
                  title="Inspect this turn in Context Explorer"
                  onClick={() => navigate(`/chats/${encodeURIComponent(c.session_id)}?tab=context&turn=${i + 1}`)}
                >
                  <Sparkles size={10} />Turn
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-6 shrink-0 px-2 text-[10px]"
                  title="Ask or follow up in Console"
                  onClick={() => navigate(`/console?prompt=${encodeURIComponent(askPrompt)}`)}
                >
                  <Terminal size={10} />Ask
                </Button>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
