import { useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, FileCode2, Folder, FolderOpen } from "lucide-react";
import { Num } from "../components/Num";
import { cn } from "../lib/utils";
import type { GraphNode } from "./graphTypes";

type TreeDir = {
  kind: "dir";
  name: string;
  path: string;
  children: TreeEntry[];
  fileCount: number;
};

type TreeFile = {
  kind: "file";
  name: string;
  path: string;
  inDegree: number;
};

type TreeEntry = TreeDir | TreeFile;

function buildTree(nodes: GraphNode[]): TreeDir {
  const root: TreeDir = { kind: "dir", name: "", path: "", children: [], fileCount: 0 };
  const dirMap = new Map<string, TreeDir>([["", root]]);

  for (const n of nodes) {
    const parts = n.id.split("/").filter(Boolean);
    if (!parts.length) continue;
    let cur = root;
    let acc = "";
    for (let i = 0; i < parts.length - 1; i++) {
      acc = acc ? `${acc}/${parts[i]}` : parts[i];
      let sub = dirMap.get(acc);
      if (!sub) {
        sub = { kind: "dir", name: parts[i], path: acc, children: [], fileCount: 0 };
        dirMap.set(acc, sub);
        cur.children.push(sub);
      }
      cur = sub;
    }
    cur.children.push({
      kind: "file",
      name: parts[parts.length - 1],
      path: n.id,
      inDegree: n.in_degree ?? 0,
    });
  }

  const finalize = (dir: TreeDir): number => {
    let count = 0;
    for (const c of dir.children) {
      count += c.kind === "dir" ? finalize(c) : 1;
    }
    dir.fileCount = count;
    dir.children.sort((a, b) => {
      if (a.kind !== b.kind) return a.kind === "dir" ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
    return count;
  };
  finalize(root);
  return root;
}

function ancestorDirs(filePath: string | null): string[] {
  if (!filePath) return [];
  const parts = filePath.split("/").filter(Boolean);
  const out: string[] = [];
  let acc = "";
  for (let i = 0; i < parts.length - 1; i++) {
    acc = acc ? `${acc}/${parts[i]}` : parts[i];
    out.push(acc);
  }
  return out;
}

type Props = {
  nodes: GraphNode[];
  selectedFile: string | null;
  onSelectFile: (fileId: string) => void;
};

/** Collapsible repository file tree derived from indexed graph nodes. */
export function RepoFileTree({ nodes, selectedFile, onSelectFile }: Props) {
  const [filter, setFilter] = useState("");
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(ancestorDirs(selectedFile)));

  useEffect(() => {
    const ancestors = ancestorDirs(selectedFile);
    if (!ancestors.length) return;
    setExpanded((cur) => {
      const next = new Set(cur);
      let changed = false;
      for (const a of ancestors) {
        if (!next.has(a)) {
          next.add(a);
          changed = true;
        }
      }
      return changed ? next : cur;
    });
  }, [selectedFile]);

  const needle = filter.trim().toLowerCase();
  const filteredNodes = useMemo(
    () => (needle ? nodes.filter((n) => n.id.toLowerCase().includes(needle)) : nodes),
    [nodes, needle],
  );
  const tree = useMemo(() => buildTree(filteredNodes), [filteredNodes]);

  const toggleDir = (path: string) => {
    setExpanded((cur) => {
      const next = new Set(cur);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  };

  const renderEntry = (entry: TreeEntry, depth: number) => {
    if (entry.kind === "file") {
      const active = entry.path === selectedFile;
      return (
        <li key={entry.path}>
          <button
            type="button"
            onClick={() => onSelectFile(entry.path)}
            title={entry.path}
            style={{ paddingLeft: `${depth * 12 + 8}px` }}
            className={cn(
              "flex w-full items-center gap-1.5 rounded px-1.5 py-1 text-left font-mono text-[11px] transition-colors",
              active ? "bg-primary/15 font-medium text-primary" : "text-foreground/85 hover:bg-muted/60",
            )}
          >
            <FileCode2 size={11} className="shrink-0 text-muted-foreground" aria-hidden />
            <span className="min-w-0 flex-1 truncate">{entry.name}</span>
            {entry.inDegree > 0 ? (
              <Num p="measured" className="shrink-0 text-[10px] text-muted-foreground">
                {entry.inDegree}
              </Num>
            ) : null}
          </button>
        </li>
      );
    }

    const isOpen = needle.length > 0 || expanded.has(entry.path);
    return (
      <li key={entry.path}>
        <button
          type="button"
          onClick={() => toggleDir(entry.path)}
          style={{ paddingLeft: `${depth * 12 + 4}px` }}
          className="flex w-full items-center gap-1 rounded px-1 py-1 text-left text-[11px] text-muted-foreground hover:bg-muted/50 hover:text-foreground"
        >
          {isOpen ? <ChevronDown size={11} className="shrink-0" aria-hidden /> : <ChevronRight size={11} className="shrink-0" aria-hidden />}
          {isOpen ? <FolderOpen size={11} className="shrink-0 text-primary/80" aria-hidden /> : <Folder size={11} className="shrink-0" aria-hidden />}
          <span className="min-w-0 flex-1 truncate font-mono">{entry.name}</span>
          <Num p="measured" className="shrink-0 text-[10px] opacity-70">
            {entry.fileCount}
          </Num>
        </button>
        {isOpen ? <ul>{entry.children.map((c) => renderEntry(c, depth + 1))}</ul> : null}
      </li>
    );
  };

  return (
    <aside aria-label="Repository file tree" className="flex h-full min-h-0 flex-col border-b border-border bg-card/30 lg:border-b-0 lg:border-r">
      <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2 text-[11px]">
        <span className="font-semibold uppercase tracking-wide text-muted-foreground">Files</span>
        <span className="text-muted-foreground">
          <Num p="measured">{filteredNodes.length}</Num>
        </span>
      </div>
      <div className="border-b border-border p-2">
        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filter files…"
          aria-label="Filter repository files"
          className="h-7 w-full rounded border border-border bg-background px-2 font-mono text-[11px] outline-none focus:ring-1 focus:ring-ring"
        />
      </div>
      <ul className="scrollbar-thin min-h-0 flex-1 overflow-auto p-1.5">
        {tree.children.length === 0 ? (
          <li className="px-2 py-3 text-[11px] text-muted-foreground">No indexed files match.</li>
        ) : (
          tree.children.map((c) => renderEntry(c, 0))
        )}
      </ul>
    </aside>
  );
}
