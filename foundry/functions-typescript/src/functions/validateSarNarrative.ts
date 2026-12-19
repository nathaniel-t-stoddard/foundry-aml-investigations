import type { Double, Integer, TimestampISOString } from "@osdk/functions";
import { UserFacingError } from "@osdk/functions";
import { validateNarrative } from "../sar.js";

/** One Evidence object of the case, as Workshop passes it (label is "E" + seq). */
export interface EvidenceInput {
  seq: Integer;
  amount?: Double;
  occurredAt?: TimestampISOString;
  title?: string;
  summary?: string;
}

export interface IssueOutput {
  paragraph: Integer;
  code: string;
  severity: string;
  message: string;
}

export interface NarrativeValidation {
  valid: boolean;
  errors: Integer;
  warnings: Integer;
  paragraphs: Integer;
  citedParagraphs: Integer;
  amountsChecked: Integer;
  amountsGrounded: Integer;
  issues: IssueOutput[];
}

/**
 * Foundry Function (TypeScript v2): checks a SAR narrative against its case evidence. Backs the
 * `sarNarrativeValid` submission criterion of submitSarForApproval and the live checks in the
 * SAR editor. Every paragraph must cite evidence, citations must exist, dollar figures must match.
 */
export default function validateSarNarrative(
  narrative: string,
  evidence: EvidenceInput[],
  subjectName?: string,
): NarrativeValidation {
  if (narrative.length > 20_000) throw new UserFacingError("The narrative is longer than 20,000 characters.");
  const report = validateNarrative(
    narrative,
    evidence.map((e) => ({
      label: `E${e.seq}`,
      amount: e.amount ?? null,
      occurredAt: e.occurredAt ?? null,
      text: `${e.title ?? ""} ${e.summary ?? ""}`,
    })),
    subjectName,
  );
  const count = (s: string) => report.issues.filter((i) => i.severity === s).length as Integer;
  return {
    valid: report.valid,
    errors: count("ERROR"),
    warnings: count("WARNING"),
    paragraphs: report.paragraphs as Integer,
    citedParagraphs: report.citedParagraphs as Integer,
    amountsChecked: report.amountsChecked as Integer,
    amountsGrounded: report.amountsGrounded as Integer,
    issues: report.issues.map((i) => ({ ...i, paragraph: i.paragraph as Integer })),
  };
}
