import { api } from "../api";
import type { ObjectTypeName, ObjectTypes } from "./generated";
import type {
  ActionOrigin,
  ActionResult,
  AggregateRow,
  Metric,
  OntologyClient,
  Page,
  SearchOptions,
  Where,
} from "./types";

const base = "/api/v2/ontology";
const enc = encodeURIComponent;

/** Talks to the local Ontology emulator (backend/), whose REST shapes follow the Ontology API v2. */
export class LocalOntologyClient implements OntologyClient {
  readonly kind = "local" as const;

  search<K extends ObjectTypeName>(type: K, opts: SearchOptions = {}): Promise<Page<ObjectTypes[K]>> {
    return api(`${base}/objects/${type}/search`, { body: { pageSize: 100, ...opts } });
  }

  get<K extends ObjectTypeName>(type: K, primaryKey: string): Promise<ObjectTypes[K]> {
    return api(`${base}/objects/${type}/${enc(primaryKey)}`);
  }

  links<T>(type: ObjectTypeName, primaryKey: string, link: string, pageSize = 100): Promise<Page<T>> {
    return api(`${base}/objects/${type}/${enc(primaryKey)}/links/${link}?pageSize=${pageSize}`);
  }

  async aggregate(type: ObjectTypeName, groupBy: string[], metrics?: Metric[], where?: Where): Promise<AggregateRow[]> {
    const res = await api<{ data: AggregateRow[] }>(`${base}/objects/${type}/aggregate`, {
      body: { groupBy, ...(metrics ? { metrics } : {}), ...(where ? { where } : {}) },
    });
    return res.data;
  }

  applyAction(
    action: string,
    parameters: Record<string, unknown>,
    opts: { validateOnly?: boolean; origin?: ActionOrigin } = {},
  ): Promise<ActionResult> {
    return api(`${base}/actions/${action}/apply`, {
      body: {
        parameters,
        options: { mode: opts.validateOnly ? "VALIDATE_ONLY" : "VALIDATE_AND_EXECUTE", returnEdits: "ALL" },
        origin: opts.origin ?? "ui",
      },
    });
  }

  async executeFunction<T>(name: string, parameters: Record<string, unknown> = {}): Promise<T> {
    const res = await api<{ value: T }>(`${base}/functions/${name}/execute`, { body: { parameters } });
    return res.value;
  }
}
