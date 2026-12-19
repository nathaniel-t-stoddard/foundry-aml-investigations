/**
 * Foundry-only: Function "entityNetwork" as deployed in a Foundry Code Repository (TypeScript v2
 * Functions). It uses the repository's generated Ontology SDK (`@ontology/sdk`), so it is excluded
 * from the local type-check (see tsconfig.json). The emulator's implementation is
 * backend/app/services/functions.py (fn_entity_network), with the same output shape.
 */
import type { Client } from "@osdk/client";
import type { Double, Integer } from "@osdk/functions";
import { UserFacingError } from "@osdk/functions";
import { Counterparty, Entity, MoneyFlow } from "@ontology/sdk";

const MAX_EDGES = 80;

interface NetworkNode {
  id: string;
  kind: "ENTITY" | "COUNTERPARTY";
  label?: string;
  focus: boolean;
  openAlertCount?: Integer;
  currentModelScore?: Double;
  country?: string;
  jurisdictionRisk?: string;
}

interface NetworkEdge {
  flowId: string;
  sourceId: string;
  targetId: string;
  amount: Double;
  txnCount: Integer;
  channels?: string;
}

export default async function entityNetwork(client: Client, entityId: string, hops?: Integer, minAmount?: Double) {
  const depth = hops ?? 1;
  if (depth !== 1 && depth !== 2) throw new UserFacingError("hops must be 1 or 2");
  const floor = minAmount ?? 0;

  const flowsAround = async (node: string, budget: number) =>
    (
      await client(MoneyFlow)
        .where({ $and: [{ $or: [{ sourceId: { $eq: node } }, { targetId: { $eq: node } }] }, { amount: { $gte: floor } }] })
        .fetchPage({ $pageSize: budget, $orderBy: { amount: "desc" } })
    ).data;

  const edges = new Map<string, NetworkEdge>();
  const first = await flowsAround(entityId, MAX_EDGES);
  for (const f of first) edges.set(f.flowId, toEdge(f));
  if (depth === 2) {
    // expand through neighbouring customers only, as funnel and mule networks are traced
    const neighbours = [...new Set(first.map((f) => (f.targetId === entityId ? f.sourceId : f.targetId)))]
      .filter((n): n is string => !!n && n !== entityId && n.startsWith("ENT-"))
      .sort()
      .slice(0, 20);
    const perNode = Math.max(5, Math.floor(MAX_EDGES / Math.max(1, neighbours.length)));
    for (const n of neighbours) for (const f of await flowsAround(n, perNode)) if (!edges.has(f.flowId)) edges.set(f.flowId, toEdge(f));
  }
  const kept = [...edges.values()].sort((a, b) => b.amount - a.amount).slice(0, MAX_EDGES * 2);
  const ids = [...new Set([entityId, ...kept.flatMap((e) => [e.sourceId, e.targetId])])].sort();

  const nodes: NetworkNode[] = [];
  const entityIds = ids.filter((i) => i.startsWith("ENT-"));
  const cpIds = ids.filter((i) => !i.startsWith("ENT-"));
  if (entityIds.length) {
    for (const e of (await client(Entity).where({ entityId: { $in: entityIds } }).fetchPage({ $pageSize: entityIds.length })).data) {
      nodes.push({
        id: e.entityId, kind: "ENTITY", label: e.displayName, focus: e.entityId === entityId,
        openAlertCount: e.openAlertCount, currentModelScore: e.currentModelScore,
      });
    }
  }
  if (cpIds.length) {
    for (const c of (await client(Counterparty).where({ counterpartyId: { $in: cpIds } }).fetchPage({ $pageSize: cpIds.length })).data) {
      nodes.push({ id: c.counterpartyId, kind: "COUNTERPARTY", label: c.name, focus: false, country: c.country, jurisdictionRisk: c.jurisdictionRisk });
    }
  }
  const known = new Set(nodes.map((n) => n.id));
  return { focus: entityId, hops: depth, nodes, edges: kept.filter((e) => known.has(e.sourceId) && known.has(e.targetId)) };
}

function toEdge(f: { flowId: string; sourceId?: string; targetId?: string; amount?: number; txnCount?: number; channels?: string }): NetworkEdge {
  return {
    flowId: f.flowId,
    sourceId: f.sourceId ?? "",
    targetId: f.targetId ?? "",
    amount: (f.amount ?? 0) as Double,
    txnCount: (f.txnCount ?? 0) as Integer,
    ...(f.channels ? { channels: f.channels } : {}),
  };
}
