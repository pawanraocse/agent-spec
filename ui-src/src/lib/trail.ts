/** H-076: the drill trail (ledger row → chat → request → span) kept in the URL as `from`, so a
 *  shared link, a reload and the back button all keep the way home. Each crumb stores the page
 *  it names without its own `from`; a crumb's link rebuilds the trail up to it. */
export type Crumb = { label: string; to: string };

const MAX = 4;

export function readTrail(search: string): Crumb[] {
  const raw = new URLSearchParams(search).get("from");
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed)
      ? parsed.filter((c) => c && typeof c.label === "string" && typeof c.to === "string" && c.to.startsWith("/")).slice(-MAX)
      : [];
  } catch {
    return [];
  }
}

function stripFrom(pathAndSearch: string): string {
  const [path, query = ""] = pathAndSearch.split("?");
  const p = new URLSearchParams(query);
  p.delete("from");
  const q = p.toString();
  return q ? `${path}?${q}` : path;
}

/** `to` with a trail that ends at `here` (the page the link sits on). */
export function withTrail(to: string, here: Crumb, trail: Crumb[]): string {
  const next = [...trail, { label: here.label, to: stripFrom(here.to) }].slice(-MAX);
  const [path, query = ""] = to.split("?");
  const p = new URLSearchParams(query);
  p.set("from", JSON.stringify(next));
  return `${path}?${p.toString()}`;
}

/** The link back to crumb `i`: its own page, carrying the crumbs before it. */
export function crumbHref(trail: Crumb[], i: number): string {
  const before = trail.slice(0, i);
  if (!before.length) return trail[i].to;
  const [path, query = ""] = trail[i].to.split("?");
  const p = new URLSearchParams(query);
  p.set("from", JSON.stringify(before));
  return `${path}?${p.toString()}`;
}
