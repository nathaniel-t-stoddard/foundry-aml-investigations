"use client";

import { useMemo, useState } from "react";

export interface LineageNode {
  id: string;
  kind: "dataset" | "transform";
  label: string;
}
export interface LineageEdge {
  source: string;
  target: string;
}

/** Column per pipeline layer; inputs (extracts, reference lists, app writeback) share the first column. */
const LAYERS: Record<string, number> = {
  raw: 0,
  reference: 0,
  writeback: 0,
  clean: 1,
  resolution: 2,
  enriched: 3,
  monitoring: 4,
  ontology: 5,
};
const COL_W = 220;
const ROW_H = 30;
const NODE_W = 176;

/** Layered DAG: each node sits one column right of its deepest input. */
export function layout(nodes: LineageNode[], edges: LineageEdge[]) {
  const inputs = new Map<string, string[]>();
  for (const e of edges) inputs.set(e.target, [...(inputs.get(e.target) ?? []), e.source]);
  const depth = new Map<string, number>();
  const visit = (id: string, stack: Set<string>): number => {
    const known = depth.get(id);
    if (known !== undefined) return known;
    if (stack.has(id)) return 0;
    stack.add(id);
    const d = Math.max(-1, ...(inputs.get(id) ?? []).map((s) => visit(s, stack))) + 1;
    stack.delete(id);
    depth.set(id, d);
    return d;
  };
  for (const n of nodes) visit(n.id, new Set());
  // Datasets get one column per medallion layer when the path names it, else by depth;
  // transforms are drawn as the edges between their inputs and outputs.
  const cols = new Map<number, LineageNode[]>();
  for (const n of nodes) {
    if (n.kind !== "dataset") continue;
    const layer = LAYERS[n.id.split("/")[2] ?? ""];
    const c = layer ?? Math.floor((depth.get(n.id) ?? 0) / 2);
    cols.set(c, [...(cols.get(c) ?? []), n]);
  }
  const pos = new Map<string, { x: number; y: number }>();
  for (const [c, list] of cols) {
    list.sort((a, b) => a.label.localeCompare(b.label));
    for (const [i, n] of list.entries()) pos.set(n.id, { x: c * COL_W, y: i * ROW_H });
  }
  const maxRows = Math.max(...[...cols.values()].map((l) => l.length), 1);
  return { pos, width: Math.max(...cols.keys(), 0) * COL_W + NODE_W + 4, height: maxRows * ROW_H, depth };
}

const short = (path: string) => path.replace("/AmlInvestigations/", "");

export function LineageGraph({ nodes, edges }: { nodes: LineageNode[]; edges: LineageEdge[] }) {
  const [hover, setHover] = useState<string | null>(null);
  const { pos, width, height } = useMemo(() => layout(nodes, edges), [nodes, edges]);
  // collapse dataset -> transform -> dataset into dataset -> dataset links labelled by the transform
  const links = useMemo(() => {
    const outOf = new Map<string, string[]>();
    for (const e of edges) outOf.set(e.source, [...(outOf.get(e.source) ?? []), e.target]);
    const out: { from: string; to: string; via: string }[] = [];
    for (const n of nodes.filter((x) => x.kind === "transform")) {
      const ins = edges.filter((e) => e.target === n.id).map((e) => e.source);
      for (const i of ins) for (const o of outOf.get(n.id) ?? []) out.push({ from: i, to: o, via: n.label });
    }
    return out;
  }, [nodes, edges]);
  const related = useMemo(() => {
    if (!hover) return null;
    const s = new Set([hover]);
    let grew = true;
    while (grew) {
      grew = false;
      for (const l of links) {
        if (s.has(l.to) && !s.has(l.from)) {
          s.add(l.from);
          grew = true;
        }
      }
    }
    for (const l of links) if (l.from === hover) s.add(l.to);
    return s;
  }, [hover, links]);

  return (
    <div className="overflow-x-auto">
      <svg width={width} height={height + 10} role="img" aria-label="Dataset lineage">
        {links.map((l, i) => {
          const a = pos.get(l.from);
          const b = pos.get(l.to);
          if (!a || !b) return null;
          const x1 = a.x + NODE_W;
          const y1 = a.y + 12;
          const x2 = b.x;
          const y2 = b.y + 12;
          const on = related ? related.has(l.from) && related.has(l.to) : false;
          return (
            <path
              key={i}
              d={`M${x1},${y1} C${x1 + 24},${y1} ${x2 - 24},${y2} ${x2},${y2}`}
              fill="none"
              stroke={on ? "var(--color-ink)" : "var(--color-rule)"}
              strokeWidth={on ? 1.5 : 1}
            >
              <title>{l.via}</title>
            </path>
          );
        })}
        {nodes
          .filter((n) => n.kind === "dataset")
          .map((n) => {
            const p = pos.get(n.id);
            if (!p) return null;
            const dim = related ? !related.has(n.id) : false;
            const layer = short(n.id).split("/")[0];
            return (
              // biome-ignore lint/a11y/noStaticElementInteractions: hover/focus only highlights lineage; the dataset table carries the same data
              <g
                key={n.id}
                transform={`translate(${p.x},${p.y})`}
                tabIndex={0}
                aria-label={n.id}
                onMouseEnter={() => setHover(n.id)}
                onMouseLeave={() => setHover(null)}
                onFocus={() => setHover(n.id)}
                onBlur={() => setHover(null)}
                opacity={dim ? 0.35 : 1}
              >
                <rect
                  width={NODE_W}
                  height={24}
                  rx={2}
                  fill={layer === "ontology" ? "var(--color-ink)" : "var(--color-panel)"}
                  stroke="var(--color-ink-2)"
                  strokeWidth={0.75}
                />
                <text
                  x={8}
                  y={16}
                  fontSize={12}
                  fill={layer === "ontology" ? "var(--color-panel)" : "var(--color-ink)"}
                >
                  {short(n.id)}
                </text>
                <title>{n.id}</title>
              </g>
            );
          })}
      </svg>
    </div>
  );
}
