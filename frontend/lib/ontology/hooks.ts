"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { useAuth } from "../auth";
import { getOntologyClient } from "./index";
import type {
  ActionOrigin,
  ActionResult,
  AggregateRow,
  Metric,
  ObjectTypeName,
  ObjectTypes,
  Page,
  SearchOptions,
  Where,
} from "./types";

export function useSearch<K extends ObjectTypeName>(type: K, opts: SearchOptions = {}, enabled = true) {
  const { ready } = useAuth();
  return useQuery<Page<ObjectTypes[K]>>({
    queryKey: ["search", type, opts],
    queryFn: async () => (await getOntologyClient()).search(type, opts),
    enabled: ready && enabled,
  });
}

export function useObject<K extends ObjectTypeName>(type: K, primaryKey: string | undefined) {
  const { ready } = useAuth();
  return useQuery<ObjectTypes[K]>({
    queryKey: ["object", type, primaryKey],
    queryFn: async () => (await getOntologyClient()).get(type, primaryKey!),
    enabled: ready && Boolean(primaryKey),
  });
}

export function useLinks<T>(type: ObjectTypeName, primaryKey: string | undefined, link: string, pageSize = 200) {
  const { ready } = useAuth();
  return useQuery<Page<T>>({
    queryKey: ["links", type, primaryKey, link, pageSize],
    queryFn: async () => (await getOntologyClient()).links<T>(type, primaryKey!, link, pageSize),
    enabled: ready && Boolean(primaryKey),
  });
}

export function useAggregate(type: ObjectTypeName, groupBy: string[], metrics?: Metric[], where?: Where) {
  const { ready } = useAuth();
  return useQuery<AggregateRow[]>({
    queryKey: ["aggregate", type, groupBy, metrics, where],
    queryFn: async () => (await getOntologyClient()).aggregate(type, groupBy, metrics, where),
    enabled: ready,
  });
}

export function useFunction<T>(name: string, parameters: Record<string, unknown> = {}, enabled = true) {
  const { ready } = useAuth();
  return useQuery<T>({
    queryKey: ["function", name, parameters],
    queryFn: async () => (await getOntologyClient()).executeFunction<T>(name, parameters),
    enabled: ready && enabled,
  });
}

export function useApplyAction() {
  const queryClient = useQueryClient();
  return useMutation<
    ActionResult,
    Error,
    { action: string; parameters: Record<string, unknown>; origin?: ActionOrigin }
  >({
    mutationFn: async ({ action, parameters, origin }) =>
      (await getOntologyClient()).applyAction(action, parameters, origin ? { origin } : {}),
    onSuccess: () => {
      // Actions can change any object; refetch everything the screen shows (cheap at this scale).
      void queryClient.invalidateQueries();
    },
  });
}

export async function validateAction(action: string, parameters: Record<string, unknown>) {
  return (await getOntologyClient()).applyAction(action, parameters, { validateOnly: true });
}

export interface ActionParameterMeta {
  name: string;
  dataType: "string" | "integer" | "double" | "objectReference";
  required: boolean;
  objectType: ObjectTypeName | null;
  allowedValues: (string | number)[] | null;
  min: number | null;
  max: number | null;
  minLength: number | null;
  maxLength: number | null;
}
export interface ActionTypeMeta {
  apiName: string;
  displayName: string;
  description: string;
  parameters: ActionParameterMeta[];
  submissionCriteria: string[];
  edits: string[];
}
export interface PropertyMeta {
  apiName: string;
  dataType: string;
  displayName: string;
  description: string | null;
  column: string;
}
export interface ObjectTypeMeta {
  apiName: ObjectTypeName;
  displayName: string;
  pluralDisplayName: string;
  description: string;
  primaryKey: string;
  titleProperty: string;
  icon: string;
  backingDataset: string;
  properties: PropertyMeta[];
  links: { apiName: string; targetObjectType: ObjectTypeName; cardinality: "ONE" | "MANY"; linkType: string }[];
}
export interface OntologyMeta {
  apiName: string;
  displayName: string;
  objectTypes: ObjectTypeMeta[];
  actionTypes: ActionTypeMeta[];
  functions: { apiName: string; description: string; parameters: Record<string, string> }[];
}

export function useOntologyMeta() {
  const { ready } = useAuth();
  return useQuery<OntologyMeta>({
    queryKey: ["ontology-meta"],
    queryFn: () => api<OntologyMeta>("/api/v2/ontology"),
    enabled: ready,
    staleTime: Number.POSITIVE_INFINITY,
  });
}
