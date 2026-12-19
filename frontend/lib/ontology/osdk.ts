/**
 * Foundry seam: the same OntologyClient backed by the official OSDK 2.x client. Selected when
 * NEXT_PUBLIC_FOUNDRY_URL is set. In a Foundry deployment the generated `@ontology/sdk` definitions
 * replace the minimal `{ type, apiName }` definitions used here; this file compiles against the real
 * @osdk/client types but has not been exercised against a live Foundry stack (see docs/foundry-mapping.md).
 */
import type { ActionDefinition, Client, ObjectTypeDefinition, QueryDefinition } from "@osdk/client";
import { createClient } from "@osdk/client";
import { createPublicOauthClient } from "@osdk/oauth";
import type { ObjectTypeName, ObjectTypes } from "./generated";
import type { ActionResult, AggregateRow, Metric, OntologyClient, Page, SearchOptions, Where } from "./types";

type Loose = {
  where(w: unknown): Loose;
  fetchPage(args: unknown): Promise<{ data: unknown[]; nextPageToken?: string; totalCount?: string }>;
  fetchOne(pk: string): Promise<unknown>;
  aggregate(args: unknown): Promise<unknown>;
};

const objectType = (apiName: string) => ({ type: "object", apiName }) as unknown as ObjectTypeDefinition;

export class OsdkOntologyClient implements OntologyClient {
  readonly kind = "osdk" as const;
  private readonly client: Client;

  constructor(foundryUrl: string, ontologyRid: string, clientId: string, redirectUrl: string) {
    const auth = createPublicOauthClient(clientId, foundryUrl, redirectUrl);
    this.client = createClient(foundryUrl, ontologyRid, auth);
  }

  private set(type: string): Loose {
    return this.client(objectType(type)) as unknown as Loose;
  }

  async search<K extends ObjectTypeName>(type: K, opts: SearchOptions = {}): Promise<Page<ObjectTypes[K]>> {
    const page = await this.set(type)
      .where(opts.where ?? {})
      .fetchPage({
        $pageSize: opts.pageSize ?? 100,
        ...(opts.pageToken ? { $nextPageToken: opts.pageToken } : {}),
        ...(opts.orderBy ? { $orderBy: opts.orderBy } : {}),
        ...(opts.select ? { $select: opts.select } : {}),
      });
    return {
      data: page.data as ObjectTypes[K][],
      nextPageToken: page.nextPageToken ?? null,
      totalCount: Number(page.totalCount ?? page.data.length),
    };
  }

  async get<K extends ObjectTypeName>(type: K, primaryKey: string): Promise<ObjectTypes[K]> {
    return (await this.set(type).fetchOne(primaryKey)) as ObjectTypes[K];
  }

  async links<T>(type: ObjectTypeName, primaryKey: string, link: string, pageSize = 100): Promise<Page<T>> {
    const obj = (await this.set(type).fetchOne(primaryKey)) as {
      $link: Record<string, { fetchPage(a: unknown): Promise<{ data: T[]; nextPageToken?: string }> }>;
    };
    const page = await obj.$link[link]!.fetchPage({ $pageSize: pageSize });
    return { data: page.data, nextPageToken: page.nextPageToken ?? null, totalCount: page.data.length };
  }

  async aggregate(type: ObjectTypeName, groupBy: string[], metrics: Metric[] = [{ op: "count" }], where?: Where) {
    const select: Record<string, string> = {};
    for (const m of metrics)
      select[m.op === "count" ? "$count" : `${m.property}:${m.op}`] = m.op === "count" ? "unordered" : "unordered";
    const result = (await this.set(type)
      .where(where ?? {})
      .aggregate({ $select: select, $groupBy: Object.fromEntries(groupBy.map((g) => [g, "exact"])) })) as {
      $group: Record<string, string | number | boolean | null>;
      [k: string]: unknown;
    }[];
    return result.map(({ $group, ...rest }) => ({ group: $group, ...rest })) as AggregateRow[];
  }

  async applyAction(
    action: string,
    parameters: Record<string, unknown>,
    opts: { validateOnly?: boolean } = {},
  ): Promise<ActionResult> {
    const def = { type: "action", apiName: action } as ActionDefinition;
    const run = this.client(def) as unknown as { applyAction(p: unknown, o: unknown): Promise<unknown> };
    const res = await run.applyAction(parameters, opts.validateOnly ? { $validateOnly: true } : { $returnEdits: true });
    return {
      validation: { result: "VALID", parameters: {}, submissionCriteria: [] },
      result: res as Record<string, unknown>,
    };
  }

  async executeFunction<T>(name: string, parameters: Record<string, unknown> = {}): Promise<T> {
    const def = { type: "query", apiName: name } as QueryDefinition;
    const q = this.client(def) as unknown as { executeFunction(p: unknown): Promise<T> };
    return q.executeFunction(parameters);
  }
}
