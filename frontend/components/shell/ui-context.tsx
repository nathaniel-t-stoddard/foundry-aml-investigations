"use client";

import { createContext, type ReactNode, useContext, useMemo, useState } from "react";
import type { ActionOrigin } from "@/lib/ontology/types";

export interface ActionRequest {
  action: string;
  prefill?: Record<string, unknown>;
  origin?: ActionOrigin;
  /** Parameters the screen already decided (the alert being escalated): shown read-only. */
  locked?: string[];
}

interface UiState {
  actionRequest: ActionRequest | null;
  openAction: (req: ActionRequest) => void;
  closeAction: () => void;
}

const UiContext = createContext<UiState | null>(null);

export function UiProvider({ children }: { children: ReactNode }) {
  const [actionRequest, setActionRequest] = useState<ActionRequest | null>(null);
  const value = useMemo<UiState>(
    () => ({ actionRequest, openAction: setActionRequest, closeAction: () => setActionRequest(null) }),
    [actionRequest],
  );
  return <UiContext.Provider value={value}>{children}</UiContext.Provider>;
}

export function useUi(): UiState {
  const ctx = useContext(UiContext);
  if (!ctx) throw new Error("useUi must be used inside UiProvider");
  return ctx;
}
