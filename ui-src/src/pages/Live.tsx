import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Radio } from "lucide-react";
import { useLive, useRequest, useRequests, type Filters } from "../api/traces";
import { Num } from "../components/Num";
import { Empty } from "../components/ui/card";
import { RequestFeed } from "../features/RequestFeed";
import { RequestView } from "../features/RequestView";
import { cn } from "../lib/utils";
import { CopyButton } from "../components/CopyButton";
import { Skeleton } from "../components/ui/skeleton";

const SETUP = "./install.sh --register \"$(pwd)\"";

function useWide(query = "(min-width: 768px)"): boolean {
  const [wide, setWide] = useState(() => typeof window === "undefined" || !window.matchMedia || window.matchMedia(query).matches);
  useEffect(() => {
    if (!window.matchMedia) return;
    const m = window.matchMedia(query);
    const on = () => setWide(m.matches);
    m.addEventListener?.("change", on);
    return () => m.removeEventListener?.("change", on);
  }, [query]);
  return wide;
}

/** Live space (§14.2): request feed + the selected request as an orchestration graph. On a
 *  narrow screen the list and the request are separate screens: /requests is the list,
 *  /requests/:id the request with a way back. */
export function Live() {
  const { id } = useParams();
  const nav = useNavigate();
  const [filters, setFilters] = useState<Filters>({});
  const list = useRequests(filters);
  const live = useLive(true);
  const wide = useWide();
  const selected = id ? decodeURIComponent(id) : wide ? list.data?.requests[0]?.trace_id ?? null : null;
  const detail = useRequest(selected);

  useEffect(() => {
    if (wide && !id && list.data?.requests[0]) nav(`/requests/${encodeURIComponent(list.data.requests[0].trace_id)}`, { replace: true });
  }, [wide, id, list.data, nav]);

  const empty = list.data && list.data.total === 0 && !filters.q && !filters.source && !filters.skill && !filters.status;
  return (
    <div className="flex h-full min-h-0">
      <aside className={cn("w-full shrink-0 flex-col border-r border-border md:flex md:w-[340px]", id ? "hidden" : "flex")}>
        <div className="flex items-center justify-between border-b border-border px-3 py-2">
          <h1 className="text-sm font-semibold">Live</h1>
          <span className={cn("inline-flex items-center gap-1.5 text-[11px]", live.state === "live" ? "text-success" : "text-muted-foreground")} title="Server-Sent Events on /api/live; falls back to 2 s polling">
            <Radio size={12} className={live.state === "live" ? "animate-pulse" : ""} />
            {live.state === "live" ? "streaming" : live.state}
            {live.rows ? <span className="text-muted-foreground">· <Num p="measured">{live.rows}</Num> events</span> : null}
          </span>
        </div>
        <div className="min-h-0 flex-1">
          <RequestFeed
            data={list.data}
            loading={list.isLoading}
            filters={filters}
            setFilters={setFilters}
            selected={selected}
            onSelect={(t) => nav(`/requests/${encodeURIComponent(t.trace_id)}`)}
          />
        </div>
      </aside>
      <section className={cn("min-w-0 flex-1 flex-col md:flex", id ? "flex" : "hidden")}>
        {id ? (
          <button type="button" onClick={() => nav("/requests")}
            className="flex items-center gap-1.5 border-b border-border px-3 py-2 text-xs text-primary md:hidden">
            <ArrowLeft size={12} />All requests
          </button>
        ) : null}
        <div className="min-h-0 flex-1">
        {empty ? (
          <Empty
            title="No requests yet"
            hint={<>Register this workspace so Cursor's hooks write every prompt, tool call, subagent and response to <code>.agent-spec/metrics/events.jsonl</code>; requests then appear here as they happen. History from Cursor's local store appears after <code>agent-spec-platform.py ingest traces</code>.</>}
            action={<CopyButton variant="outline" text={SETUP}>Copy: {SETUP}</CopyButton>}
          />
        ) : detail.data ? (
          <RequestView key={detail.data.trace.trace_id} detail={detail.data} />
        ) : detail.isError ? (
          <Empty title="Request not found" hint="It may have been rotated out of events.jsonl." />
        ) : (
          <Skeleton lines={6} block label="Loading request" className="p-6" />
        )}
        </div>
      </section>
    </div>
  );
}
