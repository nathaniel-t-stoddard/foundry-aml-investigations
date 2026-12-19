"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, setToken } from "./api";

export type Persona = "analyst" | "investigator" | "investigator2" | "bsa_officer" | "admin";
export const PERSONAS: Persona[] = ["analyst", "investigator", "investigator2", "bsa_officer", "admin"];
export interface User {
  username: Persona;
  display_name: string;
  title: string;
  groups: string[];
}

interface AuthState {
  persona: Persona;
  user: User | null;
  ready: boolean;
  error: string | null;
  setPersona: (p: Persona) => void;
  can: (group: string) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);
const STORAGE_KEY = "aml-investigations.persona";

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [persona, setPersonaState] = useState<Persona>("investigator");
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Restore the last persona once, after hydration (localStorage is not available on the server).
  useEffect(() => {
    const stored = window.localStorage.getItem(STORAGE_KEY) as Persona | null;
    if (stored && PERSONAS.includes(stored)) setPersonaState(stored);
  }, []);

  useEffect(() => {
    let cancelled = false;
    setReady(false);
    api<{ accessToken: string; user: User }>("/api/auth/token", { body: { persona } })
      .then((res) => {
        if (cancelled) return;
        setToken(res.accessToken);
        setUser(res.user);
        setError(null);
        setReady(true);
        void queryClient.invalidateQueries();
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Sign-in failed");
      });
    return () => {
      cancelled = true;
    };
  }, [persona, queryClient]);

  const setPersona = useCallback((p: Persona) => {
    window.localStorage.setItem(STORAGE_KEY, p);
    setPersonaState(p);
  }, []);

  const value = useMemo<AuthState>(
    () => ({
      persona,
      user,
      ready,
      error,
      setPersona,
      can: (group: string) => Boolean(user?.groups.includes(group) || user?.groups.includes("admin")),
    }),
    [persona, user, ready, error, setPersona],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
