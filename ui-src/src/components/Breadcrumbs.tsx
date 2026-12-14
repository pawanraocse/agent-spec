import { ChevronRight } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { crumbHref, readTrail, withTrail } from "../lib/trail";

/** H-076: the way back to the total that sent you here; renders nothing without a trail. */
export function Breadcrumbs({ current }: { current: string }) {
  const { search } = useLocation();
  const trail = readTrail(search);
  if (!trail.length) return null;
  return (
    <nav aria-label="Breadcrumb" className="mb-2 flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
      {trail.map((c, i) => (
        <span key={i} className="flex items-center gap-1">
          <Link to={crumbHref(trail, i)} className="hover:text-foreground hover:underline">{c.label}</Link>
          <ChevronRight className="h-3 w-3" aria-hidden />
        </span>
      ))}
      <span aria-current="page" className="text-foreground">{current}</span>
    </nav>
  );
}

/** A link builder for the page this hook runs on: the links it makes carry the trail on. */
export function useTrailLink(label: string) {
  const { pathname, search } = useLocation();
  const trail = readTrail(search);
  return (to: string) => withTrail(to, { label, to: pathname + search }, trail);
}
