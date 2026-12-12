import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, FolderInput, FolderMinus, FolderPlus } from "lucide-react";
import { useState } from "react";
import { apiGet, apiPost } from "../api/client";
import { Num } from "../components/Num";
import { Badge } from "../components/ui/badge";
import { Card } from "../components/ui/card";
import { relTime } from "../lib/utils";
import { ConfirmButton } from "../components/ConfirmButton";

export type SourceFolder = {
  slug: string;
  state: "this project" | "added" | "matched by name" | "excluded" | "other";
  location: string;
  sessions: number;
  newest: string | null;
  requests: number | null;
};
export type TranscriptSourcesData = {
  cursor_projects: string[];
  own_slug: string;
  alias_file: string;
  override: string | null;
  folders: SourceFolder[];
  stores?: { name: string; path: string; chats: number | null; bytes: number | null }[];
  imports_dir?: string;
};
type ChangeResult = { error?: string; ingest?: Record<string, number>; sources?: TranscriptSourcesData };

const TONE = { "this project": "primary", added: "success", "matched by name": "accent", excluded: "warning", other: "neutral" } as const;
const READ = new Set(["this project", "added", "matched by name"]);

/** Which ~/.cursor/projects folders feed this project's chats. Cursor names each folder after the
 *  workspace path, so chats copied from another machine (a Mac's `Users-…`) never match this
 *  workspace until they are added here. */
export function TranscriptSources() {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const q = useQuery({ queryKey: ["transcript-sources"], queryFn: () => apiGet<TranscriptSourcesData>("/api/transcripts") });
  const change = useMutation({
    mutationFn: (v: { action: "add" | "remove"; slug: string }) => apiPost<ChangeResult>("/api/transcripts", v),
    onSuccess: (data) => {
      if (!data.error) {
        qc.invalidateQueries({ queryKey: ["transcript-sources"] });
        qc.invalidateQueries({ queryKey: ["conversations"] });
      }
    },
  });
  const d = q.data;
  if (!d) return null;
  const read = d.folders.filter((f) => READ.has(f.state));
  const others = d.folders.filter((f) => !READ.has(f.state));
  const shown = all ? d.folders : read;
  const sessions = read.reduce((a, f) => a + f.sessions, 0);

  return (
    <Card>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
        className="flex w-full items-center gap-2 px-4 py-3 text-left text-xs hover:bg-muted/40">
        {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
        <FolderInput size={14} aria-hidden className="text-muted-foreground" />
        <span className="font-medium text-foreground">Transcript folders</span>
        <span className="text-muted-foreground">
          reading <Num p="measured">{read.length}</Num> of <Num p="measured">{d.folders.length}</Num> Cursor project folders · <Num p="measured">{sessions}</Num> sessions
        </span>
        {(d.stores ?? []).length > 0 && <Badge tone="neutral" className="ml-auto">{(d.stores ?? []).length} Cursor store{(d.stores ?? []).length === 1 ? "" : "s"}</Badge>}
      </button>
      {open && (
        <div className="border-t border-border">
          {d.override && (
            <p className="border-b border-border px-4 py-2 text-xs text-warning">
              AGENT_SPEC_TRANSCRIPT_ROOT is set ({d.override}); it replaces every folder below.
            </p>
          )}
          <p className="px-4 py-2 text-xs text-muted-foreground">
            Every Cursor <span className="font-mono">projects</span> folder on this machine ({d.cursor_projects.map((p, i) => <span key={p} className="font-mono">{i ? ", " : ""}{p}</span>)}).
            This project's own folder, its Windows view and folders with the same name from other machines are read automatically; Remove stops
            reading one and drops its chats, Add reads any other folder.
          </p>
          <div className="border-t border-border px-4 py-2 text-xs">
            <p className="font-medium text-foreground">Cursor stores (full conversations: every prompt, tool result, model and token count)</p>
            <ul className="mt-1 space-y-0.5">
              {(d.stores ?? []).map((st) => (
                <li key={st.name} className="flex flex-wrap items-center gap-2">
                  <Badge tone={st.name === "local" ? "primary" : "success"}>{st.name === "local" ? "this machine" : `imported: ${st.name}`}</Badge>
                  <span className="font-mono text-muted-foreground">{st.path}</span>
                  {st.chats != null && <span><Num p="measured">{st.chats}</Num> chats</span>}
                </li>
              ))}
            </ul>
            {!(d.stores ?? []).some((st) => st.name !== "local") && d.imports_dir && (
              <p className="mt-1 text-muted-foreground">
                No imported store. Copy another machine's <span className="font-mono">Cursor/User</span> folder (globalStorage/state.vscdb and
                workspaceStorage) to <span className="font-mono">{d.imports_dir}/&lt;name&gt;/User</span>, then add its folder above.
              </p>
            )}
          </div>
          {change.data?.error && <p className="px-4 pb-2 text-xs text-danger">{change.data.error}</p>}
          <table className="w-full text-xs">
            <thead className="text-left text-muted-foreground">
              <tr className="border-y border-border">
                <th className="px-4 py-1.5 font-normal">Folder</th>
                <th className="px-2 py-1.5 font-normal">Location</th>
                <th className="px-2 py-1.5 font-normal">State</th>
                <th className="px-2 py-1.5 text-right font-normal">Sessions</th>
                <th className="px-2 py-1.5 text-right font-normal">Ingested requests</th>
                <th className="px-2 py-1.5 font-normal">Newest</th>
                <th className="px-4 py-1.5" />
              </tr>
            </thead>
            <tbody>
              {shown.map((f) => (
                <tr key={f.location + "/" + f.slug} className="border-b border-border/60 last:border-0">
                  <td className="max-w-[24rem] truncate px-4 py-1.5 font-mono" title={f.slug}>{f.slug}</td>
                  <td className="max-w-[12rem] truncate px-2 py-1.5 font-mono text-muted-foreground" title={f.location}>{f.location.startsWith("/mnt/") ? "Windows" : f.location.includes("/imported/") ? "imported" : f.location.startsWith("/Users/") ? "macOS" : "local"}</td>
                  <td className="px-2 py-1.5"><Badge tone={TONE[f.state]}>{f.state}</Badge></td>
                  <td className="px-2 py-1.5 text-right"><Num p="measured">{f.sessions}</Num></td>
                  <td className="px-2 py-1.5 text-right">{f.requests == null ? "—" : <Num p="measured">{f.requests}</Num>}</td>
                  <td className="px-2 py-1.5 text-muted-foreground" title={f.newest ?? ""}>{relTime(f.newest)}</td>
                  <td className="px-4 py-1.5 text-right">
                    {f.state === "added" || f.state === "matched by name" ? (
                      <ConfirmButton disabled={change.isPending} confirmLabel="Drop its chats?" title="Stop reading this folder and drop its chats from the dashboard; Add brings them back"
                        className="rounded-md border border-border px-2 py-0.5 text-foreground hover:bg-muted"
                        onConfirm={() => change.mutate({ action: "remove", slug: f.slug })}>
                        <FolderMinus size={12} aria-hidden /> Remove
                      </ConfirmButton>
                    ) : f.state !== "this project" ? (
                      <button type="button" disabled={change.isPending} onClick={() => change.mutate({ action: "add", slug: f.slug })}
                        className="inline-flex items-center gap-1 rounded-md bg-primary px-2 py-0.5 text-primary-foreground disabled:opacity-50">
                        <FolderPlus size={12} aria-hidden /> {change.isPending && change.variables?.slug === f.slug ? "Ingesting…" : "Add"}
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {others.length > 0 && (
            <button type="button" onClick={() => setAll(!all)} className="px-4 py-2 text-xs text-primary hover:underline">
              {all ? "Hide other folders" : `Show ${others.length} other folders`}
            </button>
          )}
        </div>
      )}
    </Card>
  );
}
