import { useState } from "react";
import { Check, Copy, HardDrive, Terminal } from "lucide-react";
import { Num } from "../components/Num";
import { Button } from "../components/ui/button";
import { Card, CardHeader } from "../components/ui/card";
import { copyText, fmtBytes } from "../lib/utils";
import type { PipelineMeta } from "./graphTypes";

type Props = {
  pipeline?: PipelineMeta;
  searchChunks?: number | null;
};

const COMMANDS = [
  {
    id: "tokens-clone",
    label: "Token & overhead CLI (from agent-spec clone)",
    cmd: "python3 bin/agent-spec-tokens.py list\npython3 bin/agent-spec-tokens.py overhead --all\npython3 bin/agent-spec-tokens.py session <session-id>",
  },
  {
    id: "tokens-reg",
    label: "Token & overhead CLI (from registered project)",
    cmd: "./.agent-spec/bin/agent-spec-tokens.py list\n./.agent-spec/bin/agent-spec-tokens.py overhead --all\n./.agent-spec/bin/agent-spec-tokens.py session <session-id>",
  },
  {
    id: "graphify-cli",
    label: "Graphify context & flow CLI",
    cmd: './.agent-spec/bin/graphify-cli.py context --task "the sync process"\n./.agent-spec/bin/graphify-cli.py flow --from bin/aspec_platform/serve.py --depth 3',
  },
];

/** Static operator CLI reference and real on-disk index artifacts for What & How. */
export function OperatorCommandsCard({ pipeline, searchChunks }: Props) {
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const copy = async (id: string, text: string) => {
    if (await copyText(text)) {
      setCopiedId(id);
      setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1500);
    }
  };

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader
          title={<span className="flex items-center gap-2"><Terminal size={14} className="text-primary" aria-hidden />Operator CLI commands</span>}
          subtitle="Run from the folder you opened in Cursor. Transcripts live at ~/.cursor/projects/<workspace-slug>/agent-transcripts/<session>.jsonl."
        />
        <div className="space-y-3 p-4 text-xs">
          {COMMANDS.map((c) => (
            <div key={c.id} className="space-y-1">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-medium text-muted-foreground">{c.label}</span>
                <Button size="sm" variant="ghost" onClick={() => copy(c.id, c.cmd)}>
                  {copiedId === c.id ? <Check size={11} aria-hidden /> : <Copy size={11} aria-hidden />}
                  {copiedId === c.id ? "Copied" : "Copy"}
                </Button>
              </div>
              <pre className="overflow-x-auto rounded-md border border-border bg-background p-2.5 font-mono text-[11px] leading-relaxed text-foreground">
                {c.cmd}
              </pre>
            </div>
          ))}
        </div>
      </Card>

      <Card>
        <CardHeader
          title={<span className="flex items-center gap-2"><HardDrive size={14} className="text-accent" aria-hidden />Artifacts on disk</span>}
          subtitle="Measured files written by Graphify and local search ingest."
        />
        <dl className="space-y-2.5 p-4 text-xs">
          <div className="flex items-center justify-between gap-3 rounded-md border border-border bg-background px-3 py-2">
            <div>
              <dt className="font-mono font-medium">.agent-spec/graph/knowledge-graph.json</dt>
              <dd className="text-[11px] text-muted-foreground">Structural nodes, imports, symbols, and HTTP/topic wires</dd>
            </div>
            <span className="shrink-0 font-mono text-foreground">
              {pipeline ? <Num p="measured">{fmtBytes(pipeline.graph_bytes)}</Num> : "—"}
            </span>
          </div>
          <div className="flex items-center justify-between gap-3 rounded-md border border-border bg-background px-3 py-2">
            <div>
              <dt className="font-mono font-medium">.agent-spec/graph/.cache.json</dt>
              <dd className="text-[11px] text-muted-foreground">Incremental AST/regex parse cache</dd>
            </div>
            <span className="shrink-0 font-mono text-foreground">
              {pipeline ? <Num p="measured">{fmtBytes(pipeline.cache_bytes)}</Num> : "—"}
            </span>
          </div>
          <div className="flex items-center justify-between gap-3 rounded-md border border-border bg-background px-3 py-2">
            <div>
              <dt className="font-mono font-medium">.agent-spec/platform.db</dt>
              <dd className="text-[11px] text-muted-foreground">FTS5 search chunks (code, docs, rules, memory, traces)</dd>
            </div>
            <span className="shrink-0 font-mono text-foreground">
              {searchChunks != null ? <><Num p="measured">{searchChunks}</Num> chunks</> : "—"}
            </span>
          </div>
        </dl>
      </Card>
    </div>
  );
}
