import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiPost } from "../api/client";
import { Num } from "../components/Num";

export type Freshness = {
  indexed: boolean;
  ts?: string | null;
  age_s?: number | null;
  head?: string | null;
  current_head?: string | null;
  drift?: boolean;
  stale: boolean;
  reason?: string | null;
};

export type MeshRepo = {
  repo_id: string;
  path: string;
  hub: boolean;
  indexed: boolean;
  freshness?: Freshness;
};

/** "3h", "2d": how old a repo's search index is. */
export function indexAge(s?: number | null): string {
  if (s == null) return "age unknown";
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m`;
  if (s < 86400) return `${Math.round(s / 3600)}h`;
  return `${Math.round(s / 86400)}d`;
}

/** H-078: each stale repo index with why and a Rebuild that re-runs its ingest. */
export function RepoFreshness({ repos }: { repos: MeshRepo[] }) {
  const qc = useQueryClient();
  const rebuild = useMutation({
    mutationFn: (repo_id: string) => apiPost<{ ok: boolean; output: string[] }>("/api/search/repos/rebuild", { repo_id }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["search-repos"] }),
  });
  const stale = repos.filter((r) => r.freshness?.stale);
  if (!stale.length) return null;
  return (
    <ul className="space-y-1 rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-[11px]" aria-label="Stale repository indexes">
      {stale.map((r) => (
        <li key={r.repo_id} className="flex flex-wrap items-center gap-2">
          <span className="font-medium text-warning">{r.repo_id}</span>
          <span className="text-muted-foreground">
            {r.freshness?.reason}
            {r.freshness?.indexed ? <> · index <Num p="measured">{indexAge(r.freshness.age_s)}</Num> old</> : null}
            {r.freshness?.drift ? <> · built at <code>{r.freshness.head}</code>, HEAD now <code>{r.freshness.current_head}</code></> : null}
          </span>
          <button
            type="button"
            className="ml-auto rounded border border-border px-2 py-0.5 hover:bg-muted disabled:opacity-50"
            disabled={rebuild.isPending}
            onClick={() => rebuild.mutate(r.repo_id)}
          >
            {rebuild.isPending && rebuild.variables === r.repo_id ? "Rebuilding…" : "Rebuild"}
          </button>
        </li>
      ))}
      {rebuild.data && !rebuild.data.ok ? <li className="text-danger">Rebuild failed: {rebuild.data.output.join(" ")}</li> : null}
    </ul>
  );
}
