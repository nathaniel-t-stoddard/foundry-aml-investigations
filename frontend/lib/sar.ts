"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { useAuth } from "./auth";

export interface SarStatus {
  mode: "replay" | "live" | "record";
  model: string;
  effort: string;
  promptVersion: string;
  recordedDrafts: string[];
  businessDate: string;
}

export interface ValidationIssue {
  code: string;
  severity: "ERROR" | "WARNING";
  message: string;
  /** 1-based paragraph; 0 means the whole narrative. */
  paragraph: number;
}

export interface NarrativeValidation {
  valid: boolean;
  issues: ValidationIssue[];
  paragraphs: number;
  cited_paragraphs: number;
  citations: string[];
  amounts_checked: number;
  amounts_grounded: number;
  errors: number;
  warnings: number;
}

export interface SarDraft {
  source: "MODEL" | "TEMPLATE";
  narrative: string;
  paragraphs: { section: string; text: string; citations: string[] }[];
  typologies: string[];
  openQuestions: string[];
  instructionLikeEvidence: string[];
  validation: NarrativeValidation;
  promptVersion: string;
  note: string | null;
  usage: Record<string, number>;
  model: string | null;
  latencyMs: number;
  citationsJson: string;
}

export function useSarStatus() {
  const { ready } = useAuth();
  return useQuery<SarStatus>({
    queryKey: ["sar-status"],
    queryFn: () => api<SarStatus>("/api/sar/status"),
    enabled: ready,
    staleTime: 5 * 60_000,
  });
}

export function useDraftSar(caseId: string) {
  return useMutation<SarDraft, Error>({
    mutationFn: () => api<SarDraft>(`/api/sar/cases/${encodeURIComponent(caseId)}/draft`, { method: "POST" }),
  });
}
