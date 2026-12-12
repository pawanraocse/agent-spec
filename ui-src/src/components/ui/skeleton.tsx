import { cn } from "../../lib/utils";

/** Placeholder bars shaped like the content they stand in for, so the layout does not jump when
 *  data arrives. `label` is read by screen readers; the bars are decorative. */
export function Skeleton({ lines = 3, label = "Loading", className, block = false }:
  { lines?: number; label?: string; className?: string; block?: boolean }) {
  return (
    <div role="status" aria-busy="true" aria-live="polite" className={cn("space-y-2.5 p-4", className)}>
      <span className="sr-only">{label}…</span>
      {block ? <div aria-hidden className="h-24 w-full animate-pulse rounded-md bg-muted" /> : null}
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} aria-hidden className="h-3 animate-pulse rounded bg-muted"
          style={{ width: `${[92, 78, 64, 85, 70][i % 5]}%` }} />
      ))}
    </div>
  );
}

/** A page-level placeholder: a title bar, a row of stat tiles and two cards. */
export function PageSkeleton({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" aria-busy="true" className="mx-auto max-w-6xl space-y-5 p-4 sm:p-6">
      <span className="sr-only">{label}…</span>
      <div aria-hidden className="h-6 w-56 animate-pulse rounded bg-muted" />
      <div aria-hidden className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <div key={i} className="h-20 animate-pulse rounded-lg border border-border bg-muted/60" />)}
      </div>
      <div aria-hidden className="grid gap-5 lg:grid-cols-2">
        {[0, 1].map((i) => <div key={i} className="h-48 animate-pulse rounded-lg border border-border bg-muted/40" />)}
      </div>
    </div>
  );
}
