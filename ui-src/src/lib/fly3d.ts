/** H-082: the 3D views on screen register here so the command palette can list their nodes and
 *  fly the camera to one. A plain module registry: no view mounted, nothing listed. */
export type FlyTarget = { id: string; label: string };
type Entry = { name: string; list: () => FlyTarget[]; fly: (id: string) => boolean };

const views = new Map<number, Entry>();
let next = 1;

export function register3D(name: string, list: () => FlyTarget[], fly: (id: string) => boolean): () => void {
  const key = next++;
  views.set(key, { name, list, fly });
  return () => { views.delete(key); };
}

/** Targets in every mounted 3D view whose label contains `needle` (case-insensitive), capped. */
export function flyTargets(needle: string, cap = 8): { view: string; target: FlyTarget; fly: () => boolean }[] {
  const n = needle.trim().toLowerCase();
  const out: { view: string; target: FlyTarget; fly: () => boolean }[] = [];
  for (const v of views.values()) {
    for (const t of v.list()) {
      if (n && !t.label.toLowerCase().includes(n)) continue;
      out.push({ view: v.name, target: t, fly: () => v.fly(t.id) });
      if (out.length >= cap) return out;
    }
  }
  return out;
}
