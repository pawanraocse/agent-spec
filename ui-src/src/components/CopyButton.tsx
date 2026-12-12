import { Check, Copy } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { copyText } from "../lib/utils";
import { Button, type ButtonProps } from "./ui/button";

/** A button that copies `text` and says so: "Copied" for 1.5 s, or "Copy failed" when the
 *  browser refuses the clipboard. Every copy action in the dashboard goes through this one. */
export function CopyButton({ text, children, iconSize = 12, ...props }: Omit<ButtonProps, "onClick"> & { text: string; children: ReactNode; iconSize?: number }) {
  const [state, setState] = useState<"idle" | "ok" | "fail">("idle");
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  return (
    <Button size="sm" {...props} aria-live="polite"
      onClick={async () => {
        setState((await copyText(text)) ? "ok" : "fail");
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setState("idle"), 1500);
      }}>
      {state === "ok" ? <Check size={iconSize} className="text-success" aria-hidden /> : <Copy size={iconSize} aria-hidden />}
      {state === "ok" ? "Copied" : state === "fail" ? "Copy failed" : children}
    </Button>
  );
}
