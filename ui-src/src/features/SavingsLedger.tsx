import { useState } from "react";
import { Link } from "react-router-dom";
import { ChevronDown, ChevronRight, Layers } from "lucide-react";
import { Num, Prov } from "../components/Num";
import { Card, CardHeader } from "../components/ui/card";
import { cn } from "../lib/utils";
import { compact } from "./SkillSavings";
import { useTrailLink } from "../components/Breadcrumbs";

type Chat = { session_id: string; name?: string | null; prompt: string; start?: string | null; kept_out: number; resend_avoided: number };
type SourceRow = { id: string; label: string; kind: "lever" | "subagent"; kept_out: number; resend_avoided: number; calls: number; chats: number; top_chats: Chat[];
                   /** Models a subagent's spans recorded (H-070); absent for levers. */
                   models?: string[] };
type SkillRow = { id: string; skill: string; kept_out: number; resend_avoided: number; cost: number; cost_resend: number;
                  net_resend_avoided: number; requests: number; chats: number; top_chats: Chat[] };
export type Ledger = {
  kept_out: number; resend_avoided: number; chats: number; sources: SourceRow[]; skills: SkillRow[];
  potential: { saved_tokens: number; whole_file_reads: number; basis: string } | null;
};

const n = (v: number) => v.toLocaleString();

function Drill({ chats, net }: { chats: Chat[]; net?: boolean }) {
  const link = useTrailLink("Savings ledger");
  if (!chats.length) return <p className="px-3 pb-2 text-xs text-muted-foreground">No chat recorded this one.</p>;
  return (
    <ul className="space-y-1 px-3 pb-2 text-xs">
      {chats.map((c) => (
        <li key={c.session_id} className="flex items-center gap-2">
          <Link to={link(`/chats/${encodeURIComponent(c.session_id)}?tab=savings`)} className="truncate hover:text-primary hover:underline">{c.name || c.prompt || c.session_id}</Link>
          <span className="ml-auto shrink-0 text-muted-foreground">
            {compact(c.kept_out)} kept · <span className={cn(net && c.resend_avoided < 0 && "text-warning")}>{compact(c.resend_avoided)}</span> {net ? "net re-sends" : "re-sends"}
          </span>
        </li>
      ))}
    </ul>
  );
}

const plural = (v: number, one: string) => `${n(v)} ${one}${v === 1 ? "" : "s"}`;

function Row({ id, label, value, max, detail, chats, net, open, toggle }: {
  id: string; label: React.ReactNode; value: number; max: number; detail: React.ReactNode; chats: Chat[]; net?: boolean; open: boolean; toggle: (id: string) => void;
}) {
  const width = max > 0 ? Math.max(0, (value / max) * 100) : 0;
  return (
    <li className="rounded border border-border">
      <button type="button" onClick={() => toggle(id)} aria-expanded={open}
              className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs hover:bg-muted/40">
        {open ? <ChevronDown size={13} aria-hidden /> : <ChevronRight size={13} aria-hidden />}
        <span className="w-40 shrink-0 truncate 2xl:w-56" title={typeof label === "string" ? label : undefined}>{label}</span>
        <span className="relative h-2 flex-1 overflow-hidden rounded bg-muted" aria-hidden>
          <span className={cn("absolute inset-y-0 left-0 rounded", value < 0 ? "bg-warning" : "bg-success")} style={{ width: `${Math.min(100, Math.abs(width))}%` }} />
        </span>
        <span className="w-20 shrink-0 text-right font-mono"><Num p="estimated">{compact(value)}</Num></span>
        <span className="w-44 shrink-0 break-words text-right leading-snug text-muted-foreground">{detail}</span>
      </button>
      {open && <Drill chats={chats} net={net} />}
    </li>
  );
}

/** Impact: every saving by where it came from (graphify, ranged reads, edits, each subagent) and
 *  by the skill that steered it, each row opening onto the chats it mattered most in. */
export function SavingsLedger({ l }: { l?: Ledger | null }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!l || !l.kept_out) return null;
  const toggle = (id: string) => setOpen((cur) => (cur === id ? null : id));
  const maxSrc = Math.max(1, ...l.sources.map((r) => r.resend_avoided));
  const skills = l.skills.filter((s) => s.kept_out || s.cost);
  const maxSkill = Math.max(1, ...skills.map((r) => Math.abs(r.net_resend_avoided)));
  return (
    <Card>
      <CardHeader
        title={<span className="flex items-center gap-1.5"><Layers size={14} />Savings ledger: where each saving came from</span>}
        subtitle={<>One model behind every savings figure on this page: <Num p="estimated">{compact(l.kept_out)}</Num> tokens kept out and <Num p="estimated">{compact(l.resend_avoided)}</Num> re-sends avoided across {n(l.chats)} chats. Open a row for the chats behind it.</>}
        right={<Prov p="estimated" />}
      />
      <div className="grid gap-5 p-4 xl:grid-cols-2">
        <section>
          <h3 className="mb-2 text-[11px] uppercase tracking-wide text-muted-foreground">By source (re-sends avoided)</h3>
          <ul className="space-y-1.5">
            {l.sources.map((r) => (
              <Row key={r.id} id={r.id} label={r.label} value={r.resend_avoided} max={maxSrc} chats={r.top_chats}
                   open={open === r.id} toggle={toggle}
                   detail={<>{compact(r.kept_out)} kept · {plural(r.calls, "call")} · {plural(r.chats, "chat")}{r.kind === "subagent" ? <> · model {r.models?.length ? r.models.join(", ") : "not recorded"}</> : null}</>} />
            ))}
          </ul>
          {l.potential && l.potential.saved_tokens > 0 && (
            <p className="mt-3 text-xs text-muted-foreground" title={l.potential.basis}>
              Still on the table: <Num p="estimated">{compact(l.potential.saved_tokens)}</Num> tokens from <Num p="measured">{n(l.potential.whole_file_reads)}</Num> whole-file reads a graph answer could have replaced.
            </p>
          )}
        </section>
        <section>
          <h3 className="mb-2 text-[11px] uppercase tracking-wide text-muted-foreground">By skill (net of its own size, re-sent)</h3>
          {skills.length ? (
            <ul className="space-y-1.5">
              {skills.map((r) => (
                <Row key={r.id} id={r.id} label={<code>/{r.skill}</code>} value={r.net_resend_avoided} max={maxSkill} chats={r.top_chats} net
                     open={open === r.id} toggle={toggle}
                     detail={<>{compact(r.resend_avoided)} saved − {compact(r.cost_resend)} cost</>} />
              ))}
            </ul>
          ) : <p className="text-xs text-muted-foreground">No skill invoked in a recorded chat yet.</p>}
          <p className="mt-3 text-xs text-muted-foreground">A saving counts for every skill steering its request, so skill rows can overlap and do not add up to the total.</p>
        </section>
      </div>
    </Card>
  );
}
