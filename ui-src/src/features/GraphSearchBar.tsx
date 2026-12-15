import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Code2, FileCode2, Globe, Radio, Search, Sparkles, X } from "lucide-react";
import { apiGet } from "../api/client";
import { Num } from "../components/Num";
import { Badge } from "../components/ui/badge";
import { cn } from "../lib/utils";
import type { GraphNode, GraphSearchHit, GraphSearchResult } from "./graphTypes";

type SearchKind = "all" | "file" | "symbol" | "endpoint" | "topic";
type SearchMode = "find" | "context";

type Props = {
  nodes: GraphNode[];
  onSelectHit: (hit: GraphSearchHit) => void;
  onContextResult: (result: GraphSearchResult | null) => void;
  explainQuery?: string | null;
  onExplainCommit?: (q: string | null) => void;
};

const KINDS: { id: SearchKind; label: string }[] = [
  { id: "all", label: "All" },
  { id: "file", label: "Files" },
  { id: "symbol", label: "Symbols" },
  { id: "endpoint", label: "Endpoints" },
  { id: "topic", label: "Topics" },
];

const KIND_ICON = {
  file: FileCode2,
  symbol: Code2,
  endpoint: Globe,
  topic: Radio,
} as const;

function Highlight({ text, query }: { text: string; query: string }) {
  const q = query.trim();
  if (!q) return <>{text}</>;
  const idx = text.toLowerCase().indexOf(q.toLowerCase());
  if (idx === -1) return <>{text}</>;
  return (
    <>
      {text.slice(0, idx)}
      <mark className="rounded bg-primary/20 px-0.5 text-foreground">{text.slice(idx, idx + q.length)}</mark>
      {text.slice(idx + q.length)}
    </>
  );
}

/** Instant graph search bar supporting Find (files/symbols/endpoints/topics) and Kofler-style Explain (context pack). */
export function GraphSearchBar({ nodes, onSelectHit, onContextResult, explainQuery, onExplainCommit }: Props) {
  const listId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);

  const [draft, setDraft] = useState(() => explainQuery ?? "");
  const [debounced, setDebounced] = useState(() => (explainQuery ?? "").trim());
  const [kind, setKind] = useState<SearchKind>("all");
  const [mode, setMode] = useState<SearchMode>(() => (explainQuery ? "context" : "find"));
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);

  useEffect(() => {
    if (explainQuery) {
      setMode("context");
      setDraft(explainQuery);
      setDebounced(explainQuery.trim());
      setOpen(false);
    }
  }, [explainQuery]);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(draft.trim()), 60);
    return () => clearTimeout(t);
  }, [draft]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || (e.target as HTMLElement | null)?.isContentEditable) return;
      e.preventDefault();
      inputRef.current?.focus();
      setOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, []);

  // Zero-latency client file hits before the 60ms server query returns.
  const localFileHits = useMemo<GraphSearchHit[]>(() => {
    const q = draft.trim().toLowerCase();
    if (!q || mode !== "find" || (kind !== "all" && kind !== "file")) return [];
    return nodes
      .filter((n) => n.id.toLowerCase().includes(q))
      .sort((a, b) => b.in_degree - a.in_degree)
      .slice(0, 8)
      .map((n) => ({
        kind: "file" as const,
        id: n.id,
        label: n.id.split("/").pop() || n.id,
        sublabel: n.id,
        file: n.id,
        lang: n.lang,
        layer: n.layer,
        service: n.service,
        in_degree: n.in_degree,
        score: 50,
      }));
  }, [draft, kind, mode, nodes]);

  const remote = useQuery({
    queryKey: ["graph-search", debounced, kind, mode],
    enabled: debounced.length > 0,
    queryFn: () =>
      apiGet<GraphSearchResult>(
        `/api/graph/search?q=${encodeURIComponent(debounced)}&kind=${kind}&mode=${mode}&limit=24`,
      ),
  });

  useEffect(() => {
    if (mode === "context" && debounced.length > 0 && remote.data?.mode === "context") {
      onContextResult(remote.data);
    } else if (mode === "find" || !debounced) {
      onContextResult(null);
    }
  }, [mode, debounced, remote.data, onContextResult]);

  const hits = useMemo(() => {
    if (mode === "context") return remote.data?.context_files ?? [];
    if (remote.data?.hits && remote.data.query === debounced) return remote.data.hits;
    return localFileHits;
  }, [mode, remote.data, debounced, localFileHits]);

  useEffect(() => {
    setActive(0);
  }, [hits.length, debounced, kind, mode]);

  const choose = (hit: GraphSearchHit) => {
    setOpen(false);
    onSelectHit(hit);
  };

  return (
    <div ref={wrapRef} className="relative min-w-[260px] flex-1 max-w-xl">
      <div className="flex items-center gap-1.5 rounded-md border border-border bg-card/95 px-2.5 py-1 text-xs shadow-sm focus-within:ring-2 focus-within:ring-ring">
        <button
          type="button"
          onClick={() => {
            const next = mode === "find" ? "context" : "find";
            setMode(next);
            if (next === "find") onExplainCommit?.(null);
          }}
          className={cn(
            "inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium transition-colors",
            mode === "context" ? "bg-accent/15 text-accent" : "bg-muted text-muted-foreground hover:text-foreground",
          )}
          title={mode === "context" ? "Explain: graph-grounded context pack (no full-repo grep)" : "Switch to Explain mode"}
        >
          {mode === "context" ? <Sparkles size={11} aria-hidden /> : <Search size={11} aria-hidden />}
          {mode === "context" ? "Explain" : "Find"}
        </button>
        <input
          ref={inputRef}
          value={draft}
          role="combobox"
          aria-expanded={open && draft.trim().length > 0}
          aria-controls={listId}
          aria-activedescendant={hits[active] ? `${listId}-${active}` : undefined}
          aria-label="Search graph files, symbols, endpoints, topics or task context"
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            setDraft(e.target.value);
            setOpen(true);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown" && hits.length > 0) {
              e.preventDefault();
              setOpen(true);
              setActive((i) => (i + 1) % hits.length);
            } else if (e.key === "ArrowUp" && hits.length > 0) {
              e.preventDefault();
              setActive((i) => (i - 1 + hits.length) % hits.length);
            } else if (e.key === "Enter" && mode === "context" && draft.trim()) {
              e.preventDefault();
              setDebounced(draft.trim());
              setOpen(false);
              onExplainCommit?.(draft.trim());
            } else if (e.key === "Enter" && hits[active]) {
              e.preventDefault();
              choose(hits[active]);
            } else if (e.key === "Escape") {
              setOpen(false);
            }
          }}
          placeholder={
            mode === "context"
              ? 'Explain "the sync process"…'
              : "Instant search: file, Class.method, /api/route, topic… (/)"
          }
          className="h-6 w-full bg-transparent text-xs outline-none placeholder:text-muted-foreground"
        />
        {draft ? (
          <button
            type="button"
            aria-label="Clear search"
            onClick={() => {
              setDraft("");
              setDebounced("");
              onContextResult(null);
              onExplainCommit?.(null);
              inputRef.current?.focus();
            }}
            className="text-muted-foreground hover:text-foreground"
          >
            <X size={12} aria-hidden />
          </button>
        ) : (
          <kbd className="hidden rounded border border-border px-1 text-[10px] text-muted-foreground sm:inline" data-figure-exempt>
            /
          </kbd>
        )}
      </div>

      {open && draft.trim().length > 0 ? (
        <div
          id={listId}
          role="listbox"
          className="absolute left-0 right-0 top-full z-30 mt-1 overflow-hidden rounded-lg border border-border bg-card shadow-xl"
        >
          {mode === "find" ? (
            <div className="flex flex-wrap items-center gap-1 border-b border-border bg-muted/40 px-2.5 py-1.5 text-[11px]">
              {KINDS.map((k) => {
                const count = k.id === "all" ? hits.length : remote.data?.counts_by_kind?.[k.id];
                return (
                  <button
                    key={k.id}
                    type="button"
                    onClick={() => setKind(k.id)}
                    className={cn(
                      "rounded px-2 py-0.5 transition-colors",
                      kind === k.id ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground",
                    )}
                  >
                    {k.label}
                    {typeof count === "number" ? (
                      <span className="ml-1 opacity-75">
                        (<Num p="measured">{count}</Num>)
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          ) : (
            <div className="flex items-center justify-between border-b border-border bg-accent/10 px-3 py-1.5 text-[11px]">
              <span className="font-medium text-accent">
                Graph-grounded <code>context</code> pack (no full-repo grep)
              </span>
              {remote.data?.token_proof ? (
                <span className="text-success">
                  <Num p="measured">{remote.data.token_proof.reduction_pct}</Num>% smaller vs raw files
                </span>
              ) : null}
            </div>
          )}

          <div className="scrollbar-thin max-h-80 overflow-auto divide-y divide-border/50">
            {hits.length === 0 ? (
              <p className="px-3 py-4 text-xs text-muted-foreground" aria-live="polite">
                {remote.isFetching ? "Searching graph index…" : "No matching files, symbols, endpoints, or topics."}
              </p>
            ) : (
              hits.map((h, i) => {
                const Icon = KIND_ICON[h.kind] ?? FileCode2;
                return (
                  <button
                    key={`${h.kind}-${h.id}-${i}`}
                    id={`${listId}-${i}`}
                    role="option"
                    aria-selected={i === active}
                    type="button"
                    onMouseEnter={() => setActive(i)}
                    onClick={() => choose(h)}
                    className={cn(
                      "flex w-full items-center gap-2.5 px-3 py-2 text-left text-xs transition-colors",
                      i === active ? "bg-muted" : "hover:bg-muted/60",
                    )}
                  >
                    <Icon size={13} className="shrink-0 text-primary" aria-hidden />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate font-mono font-medium">
                          <Highlight text={h.label || h.file} query={draft} />
                        </span>
                        <Badge tone={h.kind === "symbol" ? "accent" : h.kind === "endpoint" ? "primary" : h.kind === "topic" ? "warning" : "neutral"}>
                          {h.sym_kind || h.kind}
                        </Badge>
                        {h.reason ? <Badge tone={h.reason === "match" ? "success" : "neutral"}>{h.reason}</Badge> : null}
                      </div>
                      <p className="truncate font-mono text-[10px] text-muted-foreground">
                        <Highlight text={h.sublabel || h.file} query={draft} />
                      </p>
                    </div>
                    {typeof h.in_degree === "number" && h.in_degree > 0 ? (
                      <span className="shrink-0 text-[10px] text-muted-foreground">
                        <Num p="measured">{h.in_degree}</Num> callers
                      </span>
                    ) : null}
                  </button>
                );
              })
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}
