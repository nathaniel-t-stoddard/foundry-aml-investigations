import type { ObjectTypeName, ObjectTypes } from "./generated";

export type * from "./generated";

export type Where = Record<string, unknown>;
export type OrderBy = Record<string, "asc" | "desc">;

export interface Page<T> {
  data: T[];
  nextPageToken: string | null;
  totalCount: number;
}

export interface SearchOptions {
  where?: Where;
  orderBy?: OrderBy;
  pageSize?: number;
  pageToken?: string;
  select?: string[];
}

export interface Metric {
  op: "count" | "avg" | "sum" | "min" | "max";
  property?: string;
}

export interface AggregateRow {
  group: Record<string, string | number | boolean | null>;
  $count?: number;
  [metric: string]: unknown;
}

export interface CriterionResult {
  condition: string;
  result: "VALID" | "INVALID" | "NOT_EVALUATED";
  message: string;
}

export interface ValidationResult {
  result: "VALID" | "INVALID";
  parameters: Record<string, { result: "VALID" | "INVALID"; message: string; required?: boolean }>;
  submissionCriteria: CriterionResult[];
}

export interface ObjectEdit {
  type: "addObject" | "modifyObject";
  objectType: string;
  primaryKey: string;
  changedProperties: string[];
  before: Record<string, unknown> | null;
  after: Record<string, unknown>;
}

export interface ActionResult {
  validation: ValidationResult;
  result?: Record<string, unknown>;
  edits?: ObjectEdit[];
}

export type ActionOrigin = "ui" | "sar-draft";

/** The data-access seam every screen uses. Implemented by the local emulator and by the Foundry OSDK. */
export interface OntologyClient {
  readonly kind: "local" | "osdk";
  search<K extends ObjectTypeName>(type: K, opts?: SearchOptions): Promise<Page<ObjectTypes[K]>>;
  get<K extends ObjectTypeName>(type: K, primaryKey: string): Promise<ObjectTypes[K]>;
  links<T = unknown>(type: ObjectTypeName, primaryKey: string, link: string, pageSize?: number): Promise<Page<T>>;
  aggregate(type: ObjectTypeName, groupBy: string[], metrics?: Metric[], where?: Where): Promise<AggregateRow[]>;
  applyAction(
    action: string,
    parameters: Record<string, unknown>,
    opts?: { validateOnly?: boolean; origin?: ActionOrigin },
  ): Promise<ActionResult>;
  executeFunction<T>(name: string, parameters?: Record<string, unknown>): Promise<T>;
}
