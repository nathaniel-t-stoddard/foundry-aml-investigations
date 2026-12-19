"use client";

import {
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type SimulationNodeDatum,
} from "d3-force";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { moneyShort } from "@/lib/format";

export interface NetNode {
  id: string;
  kind: "ENTITY" | "COUNTERPARTY";
  label: string;
  focus: boolean;
  openAlertCount?: number | null;
  priorSarCount?: number | null;
  openWatchlistHits?: number | null;
  jurisdictionRisk?: string | null;
  country?: string | null;
}
export interface NetEdge {
  flowId: string;
  sourceId: string;
  targetId: string;
  amount: number;
  txnCount: number;
  channels?: string | null;
}

type SimNode = NetNode & SimulationNodeDatum;
interface Laid {
  nodes: (SimNode & { x: number; y: number; weight: number })[];
  edges: (NetEdge & { s: SimNode & { x: number; y: number }; t: SimNode & { x: number; y: number } })[];
}

const W = 860;
const H = 500;
const PAD_X = 150;
const PAD_Y = 40;

/** Lays the graph out once (300 ticks, no animation) so the picture is stable and reproducible. */
export function layout(nodes: NetNode[], edges: NetEdge[]): Laid {
  const sim: SimNode[] = nodes.map((n, i) => ({
    ...n,
    // deterministic start on a spiral, focus in the middle
    x: n.focus ? 0 : Math.cos(i * 2.4) * (40 + i * 6),
    y: n.focus ? 0 : Math.sin(i * 2.4) * (40 + i * 6),
    fx: n.focus ? 0 : undefined,
    fy: n.focus ? 0 : undefined,
  }));
  const byId = new Map(sim.map((n) => [n.id, n]));
  const links = edges
    .filter((e) => byId.has(e.sourceId) && byId.has(e.targetId))
    .map((e) => ({ source: e.sourceId, target: e.targetId, amount: e.amount }));
  forceSimulation(sim)
    .force(
      "link",
      forceLink<SimNode, { source: string; target: string; amount: number }>(links)
        .id((d) => d.id)
        .distance(70)
        .strength(0.6),
    )
    .force("charge", forceManyBody().strength(-220))
    .force("collide", forceCollide(18))
    .force("x", forceX(0).strength(0.05))
    .force("y", forceY(0).strength(0.07))
    .stop()
    .tick(300);
  const xs = sim.map((n) => n.x ?? 0);
  const ys = sim.map((n) => n.y ?? 0);
  const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const scale = Math.min((W - 2 * PAD_X) / Math.max(1, maxX - minX), (H - 2 * PAD_Y) / Math.max(1, maxY - minY), 1.6);
  const cx = (minX + maxX) / 2;
  const cy = (minY + maxY) / 2;
  const volume = new Map<string, number>();
  for (const e of edges) {
    volume.set(e.sourceId, (volume.get(e.sourceId) ?? 0) + e.amount);
    volume.set(e.targetId, (volume.get(e.targetId) ?? 0) + e.amount);
  }
  const placed = sim.map((n) => ({
    ...n,
    x: W / 2 + ((n.x ?? 0) - cx) * scale,
    y: H / 2 + ((n.y ?? 0) - cy) * scale,
    weight: volume.get(n.id) ?? 0,
  }));
  const pos = new Map(placed.map((n) => [n.id, n]));
  return {
    nodes: placed,
    edges: edges
      .filter((e) => pos.has(e.sourceId) && pos.has(e.targetId))
      .map((e) => ({ ...e, s: pos.get(e.sourceId)!, t: pos.get(e.targetId)! })),
  };
}

interface Label {
  x: number;
  y: number;
  anchor: "start" | "middle" | "end";
  text: string;
}

/**
 * Puts each label on the far side of its node from the focus customer, where edges are sparse, and drops a
 * label that would overlap one already placed. Callers pass nodes in priority order.
 */
export function placeLabels(
  nodes: { id: string; label: string; x: number; y: number; focus: boolean; must?: boolean }[],
  origin: { x: number; y: number },
  obstacles: { id: string; x: number; y: number }[] = [],
): Map<string, Label> {
  type Box = { x0: number; x1: number; y0: number; y1: number };
  const overlaps = (a: Box, b: Box) => a.x0 < b.x1 && a.x1 > b.x0 && a.y0 < b.y1 && a.y1 > b.y0;
  const shapes = obstacles.map((o) => ({ id: o.id, box: { x0: o.x - 10, x1: o.x + 10, y0: o.y - 10, y1: o.y + 10 } }));
  const boxes: Box[] = [];
  const out = new Map<string, Label>();
  for (const n of nodes) {
    const text = n.label.length > 26 ? `${n.label.slice(0, 25)}…` : n.label;
    const width = text.length * (n.focus ? 7.4 : 6.6);
    const dx = n.x - origin.x;
    const dy = n.y - origin.y;
    const len = Math.max(1, Math.hypot(dx, dy));
    const [ux, uy] = [dx / len, dy / len];
    const side = ux >= 0 ? "start" : "end";
    const candidates: Label[] = n.focus
      ? [{ x: n.x, y: n.y - 20, anchor: "middle", text }]
      : [
          Math.abs(ux) > 0.35
            ? { x: n.x + ux * 14, y: n.y + uy * 10 + 4, anchor: side, text }
            : { x: n.x, y: n.y + (uy < 0 ? -15 : 22), anchor: "middle", text },
          { x: n.x, y: n.y - 15, anchor: "middle", text },
          { x: n.x, y: n.y + 22, anchor: "middle", text },
          { x: n.x + (ux >= 0 ? -14 : 14), y: n.y + 4, anchor: ux >= 0 ? "end" : "start", text },
        ];
    const boxOf = (l: Label): Box => {
      const x0 = l.anchor === "start" ? l.x : l.anchor === "end" ? l.x - width : l.x - width / 2;
      return { x0: x0 - 3, x1: x0 + width + 3, y0: l.y - 12, y1: l.y + 3 };
    };
    const free = candidates.find((l) => {
      const box = boxOf(l);
      return !boxes.some((b) => overlaps(box, b)) && !shapes.some((o) => o.id !== n.id && overlaps(box, o.box));
    });
    const chosen = free ?? (n.focus || n.must ? candidates[0] : undefined);
    if (!chosen) continue;
    boxes.push(boxOf(chosen));
    out.set(n.id, chosen);
  }
  return out;
}

function flagged(n: NetNode) {
  return (n.openWatchlistHits ?? 0) > 0 || (n.openAlertCount ?? 0) > 0 || (n.priorSarCount ?? 0) > 0;
}

export function NetworkGraph({ nodes, edges }: { nodes: NetNode[]; edges: NetEdge[] }) {
  const router = useRouter();
  const laid = useMemo(() => layout(nodes, edges), [nodes, edges]);
  const [hover, setHover] = useState<string | null>(null);
  const maxAmt = Math.max(1, ...edges.map((e) => e.amount));
  const labels = useMemo(() => {
    const focus = laid.nodes.find((n) => n.focus) ?? { x: W / 2, y: H / 2 };
    const ranked = [...laid.nodes].sort(
      (a, b) => Number(b.focus) - Number(a.focus) || Number(flagged(b)) - Number(flagged(a)) || b.weight - a.weight,
    );
    const wanted = ranked.slice(0, 14).map((n) => ({ ...n, must: flagged(n) || n.jurisdictionRisk === "HIGH" }));
    return placeLabels(wanted, focus, laid.nodes);
  }, [laid]);
  const hoverLabel = useMemo(() => {
    const n = hover ? laid.nodes.find((x) => x.id === hover) : undefined;
    if (!n || labels.has(n.id)) return null;
    const focus = laid.nodes.find((x) => x.focus) ?? { x: W / 2, y: H / 2 };
    return placeLabels([n], focus).get(n.id) ?? null; // on hover, always show it
  }, [hover, laid, labels]);
  const touches = (e: NetEdge) => hover !== null && (e.sourceId === hover || e.targetId === hover);
  const summary = `${nodes.length} parties and ${edges.length} money flows. Largest flows: ${[...edges]
    .sort((a, b) => b.amount - a.amount)
    .slice(0, 3)
    .map(
      (e) =>
        `${nodes.find((n) => n.id === e.sourceId)?.label} to ${nodes.find((n) => n.id === e.targetId)?.label} ${moneyShort(e.amount)}`,
    )
    .join("; ")}.`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="mx-auto h-auto max-h-[520px] w-full" role="img" aria-label={summary}>
      <defs>
        <marker
          id="arrow"
          viewBox="0 0 10 10"
          refX="9"
          refY="5"
          markerWidth="9"
          markerHeight="9"
          markerUnits="userSpaceOnUse"
          orient="auto-start-reverse"
        >
          <path d="M0,1 L9,5 L0,9 z" fill="#8a93a6" />
        </marker>
        <marker
          id="arrow-hot"
          viewBox="0 0 10 10"
          refX="9"
          refY="5"
          markerWidth="9"
          markerHeight="9"
          markerUnits="userSpaceOnUse"
          orient="auto-start-reverse"
        >
          <path d="M0,1 L9,5 L0,9 z" fill="#141b2d" />
        </marker>
      </defs>
      {laid.edges.map((e) => {
        const dx = e.t.x - e.s.x;
        const dy = e.t.y - e.s.y;
        const len = Math.max(1, Math.hypot(dx, dy));
        const r = 13;
        const hot = touches(e);
        return (
          <line
            key={e.flowId}
            x1={e.s.x + (dx / len) * r}
            y1={e.s.y + (dy / len) * r}
            x2={e.t.x - (dx / len) * (r + 2)}
            y2={e.t.y - (dy / len) * (r + 2)}
            stroke={hot ? "#141b2d" : "#aab2c2"}
            strokeOpacity={hover && !hot ? 0.35 : 1}
            strokeWidth={1 + 4 * Math.sqrt(e.amount / maxAmt)}
            markerEnd={hot ? "url(#arrow-hot)" : "url(#arrow)"}
          >
            <title>
              {e.s.label} to {e.t.label}: {moneyShort(e.amount)} in {e.txnCount} transactions ({e.channels})
            </title>
          </line>
        );
      })}
      {laid.nodes.map((n) => {
        const isEntity = n.kind === "ENTITY";
        const fill = n.focus
          ? "#141b2d"
          : flagged(n)
            ? "#fbeae8"
            : n.jurisdictionRisk === "HIGH"
              ? "#faf0dc"
              : "#ffffff";
        const stroke = n.focus
          ? "#141b2d"
          : flagged(n)
            ? "#a8231b"
            : n.jurisdictionRisk === "HIGH"
              ? "#8a5300"
              : "#576075";
        return (
          // biome-ignore lint/a11y/noStaticElementInteractions: pointer affordance only; every party is also listed in the flows table
          <g
            key={n.id}
            transform={`translate(${n.x},${n.y})`}
            onMouseEnter={() => setHover(n.id)}
            onMouseLeave={() => setHover(null)}
            onClick={() => isEntity && !n.focus && router.push(`/entities/${n.id}`)}
            style={{ cursor: isEntity && !n.focus ? "pointer" : "default" }}
          >
            {isEntity ? (
              <circle r={n.focus ? 12 : 9} fill={fill} stroke={stroke} strokeWidth={1.5} />
            ) : (
              <rect x={-8} y={-8} width={16} height={16} rx={2} fill={fill} stroke={stroke} strokeWidth={1.5} />
            )}

            <title>
              {n.label} ({isEntity ? "customer" : `counterparty, ${n.country ?? "unknown country"}`})
            </title>
          </g>
        );
      })}
      {[...labels.entries(), ...(hoverLabel && hover ? [[hover, hoverLabel] as const] : [])].map(([id, l]) => {
        const focus = laid.nodes.find((n) => n.id === id)?.focus;
        return (
          <text
            key={`label-${id}`}
            x={l.x}
            y={l.y}
            textAnchor={l.anchor}
            fontSize={focus ? 13 : 11.5}
            fontWeight={focus ? 600 : 400}
            fill="#141b2d"
            paintOrder="stroke"
            stroke="#ffffff"
            strokeWidth={3}
            pointerEvents="none"
          >
            {l.text}
          </text>
        );
      })}
    </svg>
  );
}
