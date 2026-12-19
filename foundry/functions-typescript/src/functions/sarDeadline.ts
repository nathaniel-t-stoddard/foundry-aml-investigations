import type { DateISOString, Integer } from "@osdk/functions";
import { UserFacingError } from "@osdk/functions";
import { sarDeadline as deadline } from "../sar.js";

export interface SarDeadline {
  dueDate: DateISOString;
  daysRemaining: Integer;
  status: string;
}

/**
 * Foundry Function (TypeScript v2): SAR filing due date for a case. 30 calendar days from initial
 * detection (60 when no suspect is identified); status ON_TRACK, DUE_SOON (7 days or fewer),
 * OVERDUE or FILED. Used by the case queue's deadline column and the SAR editor header.
 */
export default function sarDeadline(
  detectedAt: DateISOString,
  today: DateISOString,
  suspectIdentified?: boolean,
  filed?: boolean,
): SarDeadline {
  try {
    const d = deadline(detectedAt, today, suspectIdentified ?? true, filed ?? false);
    return { dueDate: d.dueDate, daysRemaining: d.daysRemaining as Integer, status: d.status };
  } catch {
    throw new UserFacingError("detectedAt and today must be ISO dates (YYYY-MM-DD).");
  }
}
