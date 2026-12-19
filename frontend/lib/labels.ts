/** One vocabulary for statuses across the app: each value maps to a tone and a plain-language label. */
export type Tone = "risk" | "watch" | "clear" | "neutral" | "done";

const TONES: Record<string, Tone> = {
  HIGH: "risk",
  MEDIUM: "watch",
  LOW: "neutral",
  NEW: "neutral",
  IN_REVIEW: "watch",
  ESCALATED: "watch",
  CLOSED: "done",
  CLOSED_NO_CASE: "done",
  SAR_FILED: "done",
  OPEN: "watch",
  SAR_DRAFTING: "watch",
  PENDING_APPROVAL: "watch",
  RETURNED: "risk",
  CLOSED_NO_SAR: "done",
  LIKELY_MATCH: "risk",
  NEEDS_REVIEW: "watch",
  LIKELY_FALSE_POSITIVE: "clear",
  AUTO_CLEARED: "clear",
  CONFIRMED_MATCH: "risk",
  FALSE_POSITIVE: "clear",
  PENDING: "watch",
  DECIDED: "done",
  MATCH: "clear",
  NO_MATCH: "neutral",
  ON_TRACK: "clear",
  DUE_SOON: "watch",
  OVERDUE: "risk",
  FILED: "done",
  APPLIED: "clear",
  REJECTED: "risk",
  FAILED: "risk",
  SUCCEEDED: "clear",
};

const LABELS: Record<string, string> = {
  CLOSED_NO_CASE: "Closed, no case",
  SAR_FILED: "SAR filed",
  SAR_DRAFTING: "Drafting SAR",
  PENDING_APPROVAL: "Awaiting approval",
  RETURNED: "Returned for rework",
  CLOSED_NO_SAR: "Closed, no SAR",
  LIKELY_FALSE_POSITIVE: "Likely false positive",
  AUTO_CLEARED: "Auto-cleared",
  ON_TRACK: "On track",
  DUE_SOON: "Due soon",
  NO_MATCH: "Not a match",
  MATCH: "Same customer",
};

export function toneOf(value: string | null | undefined): Tone {
  return (value && TONES[value]) || "neutral";
}

export function labelOf(value: string | null | undefined): string {
  if (!value) return "–";
  if (LABELS[value]) return LABELS[value];
  const s = value.replace(/_/g, " ").toLowerCase();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export const TYPOLOGY: Record<string, string> = {
  structuring: "Structuring",
  funnel_account: "Funnel account",
  rapid_movement: "Rapid movement of funds",
  high_risk_jurisdiction: "High-risk jurisdiction",
  round_tripping: "Round-tripping",
  mule_ring: "Money mule ring",
  watchlist_exposure: "Watchlist exposure",
  cash_out_of_area: "Cash deposited away from home",
  unspecified: "Not recorded",
};

export const PERSONA_LABEL: Record<string, string> = {
  analyst: "Avery Chen",
  investigator: "Jordan Reyes",
  investigator2: "Sam Okafor",
  bsa_officer: "Morgan Patel",
  admin: "Platform Admin",
  seed: "Demo setup",
};

export const SOURCE_SYSTEM: Record<string, string> = {
  CORE: "Core banking",
  DIGITAL: "Digital onboarding",
  CARD: "Card platform",
  TREASURY: "Treasury services",
};
