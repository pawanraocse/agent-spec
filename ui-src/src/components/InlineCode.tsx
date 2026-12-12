import { Fragment } from "react";

/** Plain text with `backtick` spans shown as code: memory facts and findings are written in
 *  Markdown, and raw backticks read as noise. Nothing else is interpreted. */
export function InlineCode({ text }: { text: string }) {
  const parts = text.split(/(`[^`\n]+`)/g);
  return (
    <>
      {parts.map((p, i) =>
        p.length > 2 && p.startsWith("`") && p.endsWith("`")
          ? <code key={i} className="rounded bg-muted px-1 py-px font-mono text-[0.92em]">{p.slice(1, -1)}</code>
          : <Fragment key={i}>{p}</Fragment>)}
    </>
  );
}
