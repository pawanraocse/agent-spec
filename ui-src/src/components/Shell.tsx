import { useEffect, useState } from "react";
import { flyTargets } from "../lib/fly3d";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Command } from "cmdk";
import { useQuery } from "@tanstack/react-query";
import { Activity, Moon, Search, Settings, Sun, Monitor, Boxes, Network, Trophy, Inbox, Home, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { apiGet } from "../api/client";
import { useInboxCounts } from "../api/inbox";
import type { RequestList } from "../api/traces";
import { Sheet } from "./ui/sheet";
import { cn } from "../lib/utils";

const NAV = [
  { to: "/", label: "Today", icon: Home, hint: "What needs you, what the harness did, and the 14-day pulse", match: [] },
  { to: "/impact", label: "Impact", icon: Trophy, hint: "What does the harness change? Tokens kept out, A/B, retrieval accuracy", match: ["/impact", "/coach", "/learning"] },
  { to: "/requests", label: "Activity", icon: Activity, hint: "Every request, chat and workflow run, live", match: ["/requests", "/chats", "/runs"] },
  { to: "/index", label: "Index", icon: Network, hint: "Explore codebase structure, blast radius, and context packs, or run the agent", match: ["/index", "/console"] },
  { to: "/risk", label: "Inbox", icon: Inbox, hint: "Blocked risky edits, learning proposals and automations waiting on you", match: ["/risk", "/proposals", "/automations"] },
  { to: "/project", label: "Project", icon: Boxes, hint: "Skills, knowledge graph, memory, repos, health", match: ["/project"] },
];

type Theme = "dark" | "light" | "system";
type StatusBar = { graph?: { text?: string; stale?: boolean }; doctor?: { status?: string }; hooks?: Record<string, boolean>; active_jobs?: number;
  hook_coverage?: { registered: number; fired: number; missing: string[]; hints: Record<string, string>; failing_now: number; failing_events: string[]; action_needed: boolean; fix: string } | null };

function applyTheme(t: Theme) {
  const dark = t === "dark" || (t === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
  document.documentElement.classList.toggle("light", !dark);
}

function readTheme(): Theme {
  try {
    return (localStorage.getItem("aspec-theme") as Theme) || "dark";
  } catch {
    return "dark";
  }
}

function readSidebarCollapsed(): boolean {
  try {
    return localStorage.getItem("aspec-sidebar-collapsed") === "1";
  } catch {
    return false;
  }
}

/** Every page the palette can jump to: the six spaces plus their tabs. */
const PAGES: { to: string; label: string; in?: string; keys?: string }[] = [
  { to: "/impact", label: "Impact summary", in: "Impact", keys: "tokens savings a/b" },
  { to: "/coach", label: "Coach", in: "Impact", keys: "latency slow issues context budget" },
  { to: "/learning", label: "Learning", in: "Impact", keys: "facts recurrence experiences" },
  { to: "/requests", label: "Requests", in: "Activity", keys: "live traces" },
  { to: "/chats", label: "Chats", in: "Activity", keys: "sessions conversations transcripts" },
  { to: "/runs", label: "Workflow runs", in: "Activity", keys: "hub runner rca pr review launch" },
  { to: "/index", label: "Graphify index", in: "Index", keys: "knowledge graph dependencies blast explain" },
  { to: "/index?view=overview", label: "How it's indexed & CLI", in: "Index", keys: "pipeline tokens artifacts cli" },
  { to: "/console", label: "Run the agent", in: "Index", keys: "console ollama chat" },
  { to: "/risk", label: "Risky edits", in: "Inbox", keys: "approval guard blast radius" },
  { to: "/proposals", label: "Proposals", in: "Inbox", keys: "approve facts skills" },
  { to: "/automations", label: "Automations", in: "Inbox", keys: "switches autopilot" },
  { to: "/project/skills", label: "Skills & workflows", in: "Project", keys: "catalog effectiveness" },
  { to: "/project/memory", label: "Memory", in: "Project", keys: "facts remember prune" },
  { to: "/project/repos", label: "Repos", in: "Project", keys: "mesh cross-repo" },
  { to: "/project/index", label: "Search index", in: "Project", keys: "rebuild logs archive" },
  { to: "/project/health", label: "Health", in: "Project", keys: "doctor gaps guard backlog" },
  { to: "/project/live", label: "Live tests", in: "Project", keys: "ollama matrix" },
];

const ITEM = "flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm normal-case text-foreground data-[selected=true]:bg-muted";
const GROUP = "px-1 text-[10px] uppercase text-muted-foreground [&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:pt-2";

function Palette({ open, setOpen }: { open: boolean; setOpen: (o: boolean) => void }) {
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const needle = q.trim().toLowerCase();
  const reqs = useQuery({
    queryKey: ["palette", needle],
    enabled: open,
    queryFn: () => apiGet<RequestList>(`/api/requests?limit=8${needle ? `&q=${encodeURIComponent(needle)}` : ""}`),
  });
  const skills = useQuery({ queryKey: ["catalog"], enabled: open, queryFn: () => apiGet<{ skills: { id: string; name: string }[] }>("/api/catalog") });
  useEffect(() => { if (!open) setQ(""); }, [open]);
  const go = (to: string) => { setOpen(false); nav(to); };
  if (!open) return null;
  const hit = (...xs: (string | undefined)[]) => !needle || xs.some((x) => x?.toLowerCase().includes(needle));
  const spaces = NAV.filter((n) => hit(n.label, n.hint));
  const pages = needle ? PAGES.filter((p) => hit(p.label, p.in, p.keys)) : [];
  const reqRows = reqs.data?.requests ?? [];
  const fly = needle ? flyTargets(needle, 6) : [];
  const skillRows = (skills.data?.skills ?? []).filter((s) => hit(s.name)).slice(0, 8);
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 pt-[12vh] backdrop-blur-[1px]" onClick={() => setOpen(false)}>
      <Command label="Command palette" shouldFilter={false} className="w-[620px] max-w-[92vw] overflow-hidden rounded-xl border border-border bg-card shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2 border-b border-border px-3">
          <Search size={14} className="text-muted-foreground" aria-hidden />
          <Command.Input autoFocus value={q} onValueChange={setQ} placeholder="Jump to a page, search requests and skills, or explain…" className="h-11 w-full bg-transparent text-sm outline-none" />
          <kbd className="rounded border border-border px-1.5 text-[10px] text-muted-foreground">Esc</kbd>
        </div>
        <Command.List className="scrollbar-thin max-h-[50vh] overflow-auto p-1.5 text-sm">
          {pages.length ? (
            <Command.Group heading="Pages" className={GROUP}>
              {pages.map((p) => (
                <Command.Item key={p.to} value={`page ${p.to}`} onSelect={() => go(p.to)} className={ITEM}>
                  {p.label}<span className="ml-auto text-xs text-muted-foreground">{p.in}</span>
                </Command.Item>
              ))}
            </Command.Group>
          ) : null}
          {spaces.length ? (
            <Command.Group heading="Spaces" className={GROUP}>
              {spaces.map((n) => (
                <Command.Item key={n.to} value={`space ${n.to}`} onSelect={() => go(n.to)} className={ITEM}>
                  <n.icon size={14} aria-hidden />{n.label}<span className="ml-auto truncate pl-4 text-xs text-muted-foreground">{n.hint}</span>
                </Command.Item>
              ))}
            </Command.Group>
          ) : null}
          {needle ? (
            <Command.Group heading="Index" className={GROUP}>
              <Command.Item value={`explain ${needle}`} onSelect={() => go(`/index?explain=${encodeURIComponent(q.trim())}`)} className={ITEM}>
                <Network size={14} aria-hidden />Explain in Index:<span className="truncate font-medium">{q.trim()}</span>
              </Command.Item>
            </Command.Group>
          ) : null}
          {fly.length ? (
            <Command.Group heading="Fly to (3D)" className={GROUP}>
              {fly.map((f) => (
                <Command.Item key={f.view + f.target.id} value={`fly ${f.view} ${f.target.id}`} onSelect={() => { setOpen(false); f.fly(); }} className={cn(ITEM, "block truncate")}>
                  {f.target.label.slice(0, 90)}<span className="ml-2 text-xs text-muted-foreground">{f.view}</span>
                </Command.Item>
              ))}
            </Command.Group>
          ) : null}
          {reqRows.length ? (
            <Command.Group heading="Requests" className={GROUP}>
              {reqRows.map((r) => (
                <Command.Item key={r.trace_id} value={`req ${r.trace_id}`} onSelect={() => go(`/requests/${encodeURIComponent(r.trace_id)}`)} className={cn(ITEM, "block truncate")}>
                  {(r.prompt || r.trace_id).replace(/\s+/g, " ").slice(0, 90)}
                </Command.Item>
              ))}
            </Command.Group>
          ) : null}
          {skillRows.length ? (
            <Command.Group heading="Skills" className={GROUP}>
              {skillRows.map((s) => (
                <Command.Item key={s.id} value={`skill ${s.id}`} onSelect={() => go(`/project/skills`)} className={cn(ITEM, "font-mono text-xs")}>
                  /{s.name}
                </Command.Item>
              ))}
            </Command.Group>
          ) : null}
          {reqs.isFetching && !reqRows.length ? <p className="px-3 py-2 text-xs text-muted-foreground">Searching requests…</p> : null}
        </Command.List>
      </Command>
    </div>
  );
}

/** Shell: six spaces (Today, Impact, Activity, Index, Inbox, Project), Cmd-K, settings drawer, status bar. */
export function Shell() {
  const [palette, setPalette] = useState(false);
  const [settings, setSettings] = useState(false);
  const [theme, setTheme] = useState<Theme>(readTheme);
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(readSidebarCollapsed);
  const status = useQuery({ queryKey: ["status_bar"], queryFn: () => apiGet<StatusBar>("/api/status_bar"), refetchInterval: 15000 });

  useEffect(() => {
    applyTheme(theme);
    try { localStorage.setItem("aspec-theme", theme); } catch { /* storage blocked */ }
  }, [theme]);
  useEffect(() => {
    try { localStorage.setItem("aspec-sidebar-collapsed", sidebarCollapsed ? "1" : "0"); } catch { /* storage blocked */ }
  }, [sidebarCollapsed]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      }
      if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "b") {
        e.preventDefault();
        setSidebarCollapsed((c) => !c);
      }
      if (e.key === "Escape") setPalette(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const { pathname } = useLocation();
  const inbox = useInboxCounts();
  const s = status.data;
  const live = useQuery({
    queryKey: ["livetest-bar"],
    queryFn: () => apiGet<{ latest: { summary: Record<"PASS" | "FAIL" | "SKIP", number>; finished: string } | null; running: unknown }>("/api/livetest"),
    refetchInterval: 30000,
  });
  const lt = live.data?.latest?.summary;
  const hookOk = s?.hooks ? Object.values(s.hooks).filter(Boolean).length : 0;
  const cov = s?.hook_coverage;

  return (
    <div className="flex h-screen flex-col bg-background text-foreground">
      <div className="flex min-h-0 flex-1">
        <aside
          aria-label="Primary navigation"
          className={cn(
            "flex shrink-0 flex-col gap-1 border-r border-border py-3 transition-[width] duration-150",
            sidebarCollapsed ? "w-[56px] items-center px-1.5" : "w-[64px] items-center lg:w-48 lg:items-stretch lg:px-3",
          )}
        >
          <div className={cn("mb-3 flex items-center gap-2 px-1", sidebarCollapsed ? "flex-col" : "lg:justify-between")}>
            <Link to="/" className="flex items-center gap-2" title="agent-spec">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-gradient-to-br from-primary to-accent text-[11px] font-bold text-primary-foreground">as</span>
              <span className={cn("hidden text-sm font-semibold tracking-tight", !sidebarCollapsed && "lg:inline")}>agent-spec</span>
            </Link>
            <button
              type="button"
              onClick={() => setSidebarCollapsed((c) => !c)}
              aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-expanded={!sidebarCollapsed}
              title={sidebarCollapsed ? "Expand sidebar (⌘B)" : "Collapse sidebar (⌘B)"}
              className="hidden h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted/60 hover:text-foreground lg:inline-flex"
            >
              {sidebarCollapsed ? <PanelLeftOpen size={15} /> : <PanelLeftClose size={15} />}
            </button>
          </div>
          {NAV.map(({ to, label, icon: Icon, hint, match }) => {
            const active = pathname === to || match.some((m) => pathname === m || pathname.startsWith(m + "/"));
            const badge = label === "Inbox" ? inbox.total : 0;
            return (
              <Link
                key={to}
                to={to}
                title={sidebarCollapsed ? `${label} — ${hint}` : hint}
                aria-label={sidebarCollapsed ? label : undefined}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "relative flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm transition-colors",
                  sidebarCollapsed && "justify-center px-2",
                  active ? "bg-muted text-foreground" : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                )}
              >
                <Icon size={16} className="shrink-0" />
                <span className={cn("hidden", !sidebarCollapsed && "lg:inline")}>{label}</span>
                {badge ? (
                  <span className={cn(
                    "absolute right-1 top-1 rounded-full bg-warning px-1 text-[10px] font-semibold leading-4 text-background",
                    !sidebarCollapsed && "lg:static lg:ml-auto",
                  )}>
                    {badge}
                  </span>
                ) : null}
              </Link>
            );
          })}
          <div className="mt-auto flex flex-col gap-1">
            <button
              type="button"
              onClick={() => setPalette(true)}
              className={cn(
                "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm text-muted-foreground hover:bg-muted/60",
                sidebarCollapsed && "justify-center px-2",
              )}
              title="Search (Ctrl/Cmd-K)"
              aria-label={sidebarCollapsed ? "Search" : undefined}
            >
              <Search size={16} className="shrink-0" />
              <span className={cn("hidden", !sidebarCollapsed && "lg:inline")}>Search</span>
              <kbd className={cn("ml-auto hidden rounded border border-border px-1 text-[10px]", !sidebarCollapsed && "lg:inline")}>⌘K</kbd>
            </button>
            <button
              type="button"
              onClick={() => setSettings(true)}
              className={cn(
                "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm text-muted-foreground hover:bg-muted/60",
                sidebarCollapsed && "justify-center px-2",
              )}
              title="Settings"
              aria-label={sidebarCollapsed ? "Settings" : undefined}
            >
              <Settings size={16} className="shrink-0" />
              <span className={cn("hidden", !sidebarCollapsed && "lg:inline")}>Settings</span>
            </button>
          </div>
        </aside>
        <main className="min-w-0 flex-1 overflow-auto focus:outline-none" tabIndex={0} aria-label="Content">
          <Outlet />
        </main>
      </div>
      <footer className="scrollbar-thin flex h-6 items-center gap-4 overflow-x-auto whitespace-nowrap border-t border-border px-3 text-[11px] text-muted-foreground">
        <Link to="/index" className={cn("flex items-center gap-1.5 hover:text-foreground", s?.graph?.stale && "text-warning")}>
          <span className={cn("h-1.5 w-1.5 rounded-full", s?.graph?.stale ? "bg-warning" : "bg-success")} />graph {s?.graph?.text ?? "…"}
        </Link>
        <Link to="/project/health" className="flex items-center gap-1.5 hover:text-foreground">
          <span className={cn("h-1.5 w-1.5 rounded-full", s?.doctor?.status === "fail" ? "bg-danger" : s?.doctor?.status === "warn" ? "bg-warning" : "bg-success")} />doctor {s?.doctor?.status ?? "…"}
        </Link>
        {cov && cov.registered > 0 ? (
          <Link
            to="/project/health?tab=health"
            className={cn("flex items-center gap-1.5 hover:text-foreground", cov.action_needed ? "text-danger" : (cov.missing.length || cov.failing_now) && "text-warning")}
            title={[
              cov.failing_now ? `failing now: ${cov.failing_events.join(", ")}. ${cov.fix || "run agent-spec-platform.py hooks"}` : "",
              ...cov.missing.map((ev) => `${ev}: ${cov.hints[ev]}`),
            ].filter(Boolean).join("\n") || "Every registered hook has fired"}
          >
            <span className={cn("h-1.5 w-1.5 rounded-full", cov.action_needed ? "bg-danger" : cov.missing.length || cov.failing_now ? "bg-warning" : "bg-success")} />
            hooks firing {cov.fired}/{cov.registered}
          </Link>
        ) : (
          <span title="Registered Cursor hooks">hooks {hookOk}/{s?.hooks ? Object.keys(s.hooks).length : 0}</span>
        )}
        {live.data?.running ? (
          <Link to="/project/live" className="flex items-center gap-1.5 text-primary hover:text-foreground">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-primary" />live tests running
          </Link>
        ) : lt ? (
          <Link to="/project/live" className={cn("flex items-center gap-1.5 hover:text-foreground", lt.FAIL && "text-danger")}
            title={`Last live test run: ${lt.PASS} pass, ${lt.FAIL} fail, ${lt.SKIP} skip`}>
            <span className={cn("h-1.5 w-1.5 rounded-full", lt.FAIL ? "bg-danger" : "bg-success")} />live tests {lt.PASS}/{lt.PASS + lt.FAIL}
          </Link>
        ) : null}
        <span className="ml-auto hidden md:inline" title="Every figure is measured from traces unless it carries an Estimated or AI-judged tag">Untagged numbers are measured</span>
        <span className="hidden sm:inline">Ctrl/⌘-K to search</span>
      </footer>
      <Palette open={palette} setOpen={setPalette} />
      <Sheet open={settings} onOpenChange={setSettings} title="Settings" width="w-[380px]">
        <div className="space-y-5 text-xs">
          <div>
            <p className="mb-2 font-medium">Theme</p>
            <div className="inline-flex rounded-md bg-muted p-1">
              {([["dark", Moon], ["light", Sun], ["system", Monitor]] as const).map(([t, Icon]) => (
                <button key={t} type="button" onClick={() => setTheme(t)} className={cn("flex items-center gap-1.5 rounded px-2.5 py-1 capitalize", theme === t ? "bg-background shadow-sm" : "text-muted-foreground")}>
                  <Icon size={12} />{t}
                </button>
              ))}
            </div>
          </div>
          <div className="space-y-1.5">
            <p className="font-medium">Data sources</p>
            <p className="text-muted-foreground"><b className="text-foreground">Live hook</b> — Cursor hook events in <code>.agent-spec/metrics/events.jsonl</code>; durations measured.</p>
            <p className="text-muted-foreground"><b className="text-foreground">Cursor store</b> — history from Cursor's local database (unofficial); durations estimated from message times. Refresh with <code>agent-spec-platform.py ingest traces</code>; disable with <code>AGENT_SPEC_CURSOR_STORE=0</code>.</p>
            <p className="text-muted-foreground"><b className="text-foreground">Workflow</b> — hub-runner runs, joined to the request that started them.</p>
          </div>
          <div className="space-y-2">
            <p className="font-medium">Demo</p>
            <p className="text-muted-foreground"><code>bash examples/mesh-demo/demo-setup.sh</code> (in the agent-spec clone) builds a three-repo demo and replays a recorded Cursor chat through the real hooks, so every page has real traces to show. Your project is untouched.</p>
          </div>
        </div>
      </Sheet>
    </div>
  );
}
