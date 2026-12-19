"use client";

import { PERSONAS, type Persona, useAuth } from "@/lib/auth";

const ROLE: Record<Persona, string> = {
  analyst: "Avery Chen, analyst",
  investigator: "Jordan Reyes, senior investigator",
  investigator2: "Sam Okafor, senior investigator",
  bsa_officer: "Morgan Patel, BSA officer",
  admin: "Platform admin",
};

/** Demo sign-in: each persona gets a token with its own groups, and the API enforces them. */
export function PersonaSwitcher() {
  const { persona, setPersona, error } = useAuth();
  return (
    <label className="flex items-center gap-2 text-[13px] text-muted">
      <span className="hidden xl:inline">Working as</span>
      <select
        value={persona}
        onChange={(e) => setPersona(e.target.value as Persona)}
        className="h-8 rounded-[4px] border border-rule bg-sheet px-2 text-[13.5px] text-ink"
        aria-label="Demo persona"
      >
        {PERSONAS.map((p) => (
          <option key={p} value={p}>
            {ROLE[p]}
          </option>
        ))}
      </select>
      {error ? <span className="text-risk">API unreachable</span> : null}
    </label>
  );
}
