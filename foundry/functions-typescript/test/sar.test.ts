import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import sarDeadlineFn from "../src/functions/sarDeadline.js";
import validateSarNarrative from "../src/functions/validateSarNarrative.js";
import { parseAmounts, parseCitations, sarDeadline, validateNarrative, type EvidenceRef } from "../src/sar.js";

interface Vectors {
  subject: string;
  evidence: { seq: number; title: string; summary: string; amount: number | null; occurredAt: string | null }[];
  narratives: { id: string; text: string; valid: boolean; errors: string[]; warnings: string[] }[];
  citations: { text: string; labels: string[] }[];
  deadlines: { detectedAt: string; today: string; suspectIdentified: boolean; filed: boolean; dueDate: string; daysRemaining: number; status: string }[];
}

const vectors = JSON.parse(
  readFileSync(fileURLToPath(new URL("../../ontology/test-vectors/sar.json", import.meta.url)), "utf8"),
) as Vectors;
const evidence: EvidenceRef[] = vectors.evidence.map((e) => ({
  label: `E${e.seq}`, amount: e.amount, occurredAt: e.occurredAt, text: `${e.title} ${e.summary}`,
}));
const codes = (issues: { code: string; severity: string }[], severity: string) =>
  [...new Set(issues.filter((i) => i.severity === severity).map((i) => i.code))].sort();

describe("narrative validation parity with the emulator", () => {
  it.each(vectors.narratives)("$id", (v) => {
    const report = validateNarrative(v.text, evidence, vectors.subject);
    expect(report.valid).toBe(v.valid);
    expect(codes(report.issues, "ERROR")).toEqual([...new Set(v.errors)].sort());
    expect(codes(report.issues, "WARNING")).toEqual([...new Set(v.warnings)].sort());
    const fn = validateSarNarrative(
      v.text,
      vectors.evidence.map((e) => ({ seq: e.seq, title: e.title, summary: e.summary, ...(e.amount != null ? { amount: e.amount } : {}), ...(e.occurredAt ? { occurredAt: e.occurredAt } : {}) })),
      vectors.subject,
    );
    expect(fn.valid).toBe(v.valid);
    expect(fn.errors).toBe(report.issues.filter((i) => i.severity === "ERROR").length);
  });
});

describe("citation parsing", () => {
  it.each(vectors.citations)("$text", (v) => expect(parseCitations(v.text)).toEqual(v.labels));
});

describe("filing deadline", () => {
  it.each(vectors.deadlines)("$detectedAt -> $today", (v) => {
    const d = sarDeadline(v.detectedAt, v.today, v.suspectIdentified, v.filed);
    expect([d.dueDate, d.daysRemaining, d.status]).toEqual([v.dueDate, v.daysRemaining, v.status]);
    expect(sarDeadlineFn(v.detectedAt, v.today, v.suspectIdentified, v.filed).status).toBe(v.status);
  });
});

it("ignores figures inside citations and reads scaled amounts", () => {
  expect(parseAmounts("wired $26,000 [E6] on 2026-11-28")).toEqual([26000]);
  expect(parseAmounts("deposits of USD 9,400.50 and $1.2 million, then $45k")).toEqual([9400.5, 1_200_000, 45_000]);
});
