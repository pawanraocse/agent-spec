import { useEffect, useRef, useState, type ReactNode } from "react";
import { cn } from "../lib/utils";

/** Two-step button for actions that drop data: the first click arms it ("Confirm?" for 4 s),
 *  the second runs `onConfirm`. Escape or blur disarms it. */
export function ConfirmButton({ onConfirm, children, confirmLabel = "Confirm?", disabled, className, title }: {
  onConfirm: () => void; children: ReactNode; confirmLabel?: string; disabled?: boolean; className?: string; title?: string;
}) {
  const [armed, setArmed] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  return (
    <button type="button" disabled={disabled} title={title}
      className={cn("inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs transition-colors disabled:opacity-50",
        armed ? "bg-danger/15 font-medium text-danger" : "text-muted-foreground hover:text-danger", className)}
      onBlur={() => setArmed(false)}
      onKeyDown={(e) => { if (e.key === "Escape") setArmed(false); }}
      onClick={() => {
        if (armed) { window.clearTimeout(timer.current); setArmed(false); onConfirm(); return; }
        setArmed(true);
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setArmed(false), 4000);
      }}>
      {armed ? confirmLabel : children}
    </button>
  );
}
