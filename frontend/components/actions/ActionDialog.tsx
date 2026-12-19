"use client";

import clsx from "clsx";
import { Check, Minus, X } from "lucide-react";
import { useEffect, useId, useMemo, useState } from "react";
import { useUi } from "@/components/shell/ui-context";
import { Button } from "@/components/ui/Button";
import { Sheet } from "@/components/ui/Sheet";
import { ErrorState } from "@/components/ui/States";
import { ApiError } from "@/lib/api";
import { dateTime } from "@/lib/format";
import {
  type ActionParameterMeta,
  type ActionTypeMeta,
  useApplyAction,
  useOntologyMeta,
  useSearch,
  validateAction,
} from "@/lib/ontology/hooks";
import type { ActionOrigin, ActionResult, ObjectTypeName, ValidationResult } from "@/lib/ontology/types";

export const LABELS: Record<string, string> = {
  alert: "Alert",
  case: "Case",
  hit: "Screening hit",
  candidate: "Record pair",
  transaction: "Transaction",
  draftSource: "Draft source",
  justification: "Justification",
  note: "Note",
};
export const VALUE_LABELS: Record<string, string> = {
  EXPLAINED_BY_CUSTOMER_PROFILE: "Explained by the customer's profile",
  DOCUMENTED_BUSINESS_PURPOSE: "Documented business purpose",
  DUPLICATE_OF_OPEN_CASE: "Duplicate of an open case",
  DATA_QUALITY_ISSUE: "Data quality issue",
  CONFIRMED_MATCH: "Confirmed match: the customer is the listed party",
  FALSE_POSITIVE: "False positive: a different party",
  MATCH: "Same customer: link the records",
  NO_MATCH: "Different customers: keep apart",
  ACTIVITY_EXPLAINED: "Activity explained",
  INSUFFICIENT_EVIDENCE: "Insufficient evidence",
  REFERRED_TO_ANOTHER_TEAM: "Referred to another team",
  AI_DRAFT: "Model draft, unedited",
  AI_DRAFT_EDITED: "Model draft, edited",
  TEMPLATE: "Template draft",
  MANUAL: "Written by hand",
};
const label = (p: ActionParameterMeta) =>
  LABELS[p.name] ?? p.name.replace(/([A-Z])/g, " $1").replace(/^./, (c) => c.toUpperCase());

function ObjectPicker({
  param,
  value,
  onChange,
}: {
  param: ActionParameterMeta;
  value: string;
  onChange: (v: string) => void;
}) {
  const listId = useId();
  const type = param.objectType as ObjectTypeName;
  const meta = useOntologyMeta().data?.objectTypes.find((o) => o.apiName === type);
  const pk = meta?.primaryKey ?? "";
  const { data } = useSearch(type, { where: value ? { [pk]: { $startsWith: value } } : {}, pageSize: 8 }, Boolean(pk));
  return (
    <>
      <input
        list={listId}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={`${meta?.displayName ?? type} ID`}
        className="h-9 w-full rounded-[4px] border border-rule bg-sheet px-2.5 text-sm"
      />
      <datalist id={listId}>
        {data?.data.map((o) => (
          <option key={o.$primaryKey} value={o.$primaryKey}>
            {o.$title !== o.$primaryKey ? o.$title : ""}
          </option>
        ))}
      </datalist>
    </>
  );
}

function Field({
  param,
  value,
  onChange,
  result,
  hint,
  locked = false,
}: {
  param: ActionParameterMeta;
  value: unknown;
  onChange: (v: unknown) => void;
  result?: { result: string; message: string } | undefined;
  hint?: React.ReactNode;
  locked?: boolean;
}) {
  const id = useId();
  const invalid = result?.result === "INVALID" && value !== undefined && value !== "";
  const common = "h-9 w-full rounded-[4px] border bg-sheet px-2.5 text-sm";
  let input: React.ReactNode;
  if (locked) {
    input = (
      <div id={id} className="flex h-9 items-center rounded-[4px] border border-rule-soft bg-paper px-2.5 text-sm">
        {String(value ?? "")}
      </div>
    );
  } else if (param.dataType === "objectReference") {
    input = <ObjectPicker param={param} value={String(value ?? "")} onChange={onChange} />;
  } else if (param.allowedValues) {
    input = (
      <select
        id={id}
        value={String(value ?? "")}
        onChange={(e) => onChange(e.target.value || undefined)}
        className={clsx(common, "border-rule")}
      >
        <option value="">Choose…</option>
        {param.allowedValues.map((v) => (
          <option key={String(v)} value={String(v)}>
            {VALUE_LABELS[String(v)] ?? String(v)}
          </option>
        ))}
      </select>
    );
  } else if (param.dataType === "integer" || param.dataType === "double") {
    input = (
      <input
        id={id}
        type="number"
        inputMode="decimal"
        min={param.min ?? undefined}
        max={param.max ?? undefined}
        step={param.dataType === "integer" ? 1 : 0.1}
        value={value === undefined || value === null ? "" : String(value)}
        onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))}
        className={clsx(common, invalid ? "border-risk" : "border-rule")}
      />
    );
  } else if ((param.maxLength ?? 0) > 200) {
    input = (
      <textarea
        id={id}
        rows={(param.maxLength ?? 0) > 5000 ? 10 : 4}
        value={String(value ?? "")}
        onChange={(e) => onChange(e.target.value || undefined)}
        className={clsx(
          "w-full rounded-[4px] border bg-sheet px-2.5 py-2 text-sm",
          invalid ? "border-risk" : "border-rule",
        )}
      />
    );
  } else {
    input = (
      <input
        id={id}
        value={String(value ?? "")}
        onChange={(e) => onChange(e.target.value || undefined)}
        className={clsx(common, invalid ? "border-risk" : "border-rule")}
      />
    );
  }
  return (
    <div>
      <label htmlFor={id} className="mb-1 flex justify-between text-[13px]">
        <span className="font-medium">{label(param)}</span>
        <span className="text-muted">{param.required ? "required" : "optional"}</span>
      </label>
      {input}
      {invalid && result?.message ? <p className="mt-1 text-[12.5px] text-risk">{result.message}</p> : null}
      {hint}
    </div>
  );
}

function Criteria({ validation }: { validation: ValidationResult | null }) {
  if (!validation) return null;
  return (
    <ul className="space-y-1.5 text-[13px]">
      {validation.submissionCriteria.map((c, i) => (
        <li key={i} className="flex items-start gap-2">
          {c.result === "VALID" ? (
            <Check size={15} className="mt-0.5 shrink-0 text-clear" aria-label="passes" />
          ) : c.result === "INVALID" ? (
            <X size={15} className="mt-0.5 shrink-0 text-risk" aria-label="fails" />
          ) : (
            <Minus size={15} className="mt-0.5 shrink-0 text-muted" aria-label="not checked yet" />
          )}
          <span className={c.result === "INVALID" ? "text-risk" : "text-ink-2"}>
            {c.result === "VALID"
              ? criterionLabel(c.condition)
              : c.result === "INVALID"
                ? c.message
                : `${criterionLabel(c.condition)}: checked once the fields above are filled in`}
          </span>
        </li>
      ))}
    </ul>
  );
}

function criterionLabel(condition: string) {
  const text: Record<string, string> = {
    currentUserInGroup: "Your role can submit this action",
    alertIsOpen: "The alert is still open",
    caseIsActive: "The case is still active",
    assigneeIsInvestigator: "The assignee is an investigator",
    evidenceProvidedOnce: "The transaction is not already an exhibit",
    hitIsOpen: "The screening hit is unresolved",
    candidatePending: "The record pair has not been decided",
    caseAcceptsDraft: "The case accepts a narrative at this stage",
    sarNarrativeValid: "The saved narrative passes validation",
    caseAwaitingApproval: "The SAR is awaiting approval",
    fourEyes: "You did not draft or submit this SAR (four-eyes rule)",
  };
  return text[condition] ?? condition;
}

function EditsSummary({ result }: { result: ActionResult }) {
  const edits = result.edits ?? [];
  return (
    <div className="space-y-3">
      <p className="text-sm">
        Done. {edits.length} object{edits.length === 1 ? "" : "s"} changed, and the change is recorded in Activity.
      </p>
      <ul className="divide-y divide-rule-soft rounded-[4px] border border-rule text-[13px]">
        {edits.map((e, i) => (
          <li key={i} className="px-3 py-2">
            <div className="font-medium">
              {e.type === "addObject" ? "Created" : "Updated"} {e.objectType} {e.primaryKey}
            </div>
            {e.type === "modifyObject" ? (
              <div className="mt-0.5 text-muted">
                {e.changedProperties
                  .filter((p) => !["sarNarrative", "sarCitations", "properties"].includes(p))
                  .slice(0, 6)
                  .map((p) => `${p}: ${fmtValue(e.before?.[p])} to ${fmtValue(e.after[p])}`)
                  .join("; ")}
              </div>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
export const fmtValue = (v: unknown) =>
  v === null || v === undefined
    ? "empty"
    : typeof v === "number"
      ? String(Math.round(v * 10) / 10)
      : typeof v === "string" && /^\d{4}-\d{2}-\d{2}T/.test(v)
        ? dateTime(v)
        : String(v);

function ActionForm({
  meta,
  prefill,
  origin,
  locked,
  onDone,
}: {
  meta: ActionTypeMeta;
  prefill: Record<string, unknown>;
  origin: ActionOrigin;
  locked: string[];
  onDone: () => void;
}) {
  const [values, setValues] = useState<Record<string, unknown>>(prefill);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const apply = useApplyAction();
  const params = useMemo(
    () => Object.fromEntries(Object.entries(values).filter(([, v]) => v !== undefined && v !== "")),
    [values],
  );

  useEffect(() => {
    const handle = setTimeout(() => {
      validateAction(meta.apiName, params)
        .then((r) => setValidation(r.validation))
        .catch((e: unknown) => {
          if (e instanceof ApiError && e.body && typeof e.body === "object" && "validation" in e.body) {
            setValidation((e.body as { validation: ValidationResult }).validation);
          }
        });
    }, 250);
    return () => clearTimeout(handle);
  }, [meta.apiName, params]);

  if (apply.data) {
    return (
      <div className="space-y-4 p-5">
        <EditsSummary result={apply.data} />
        <Button variant="primary" onClick={onDone}>
          Done
        </Button>
      </div>
    );
  }
  return (
    <form
      className="space-y-4 p-5"
      onSubmit={(e) => {
        e.preventDefault();
        apply.mutate({ action: meta.apiName, parameters: params, origin });
      }}
    >
      {meta.parameters.map((p) => (
        <Field
          key={p.name}
          param={p}
          value={values[p.name]}
          onChange={(v) => setValues((s) => ({ ...s, [p.name]: v }))}
          result={validation?.parameters[p.name]}
          locked={locked.includes(p.name)}
        />
      ))}
      <div className="border-t border-rule pt-3">
        <h3 className="mb-2 text-[13px] font-medium text-muted">Submission checks</h3>
        <Criteria validation={validation} />
      </div>
      {apply.error ? <ErrorState error={apply.error} /> : null}
      <div className="flex gap-2 pt-1">
        <Button type="submit" variant="primary" disabled={validation?.result !== "VALID" || apply.isPending}>
          {apply.isPending ? "Submitting…" : meta.displayName}
        </Button>
        <Button variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

/** One dialog for every Action type, generated from the Ontology's action metadata. */
export function ActionDialog() {
  const { actionRequest, closeAction } = useUi();
  const { data: onto } = useOntologyMeta();
  const meta = onto?.actionTypes.find((a) => a.apiName === actionRequest?.action);
  return (
    <Sheet
      open={Boolean(actionRequest)}
      onOpenChange={(o) => !o && closeAction()}
      title={meta?.displayName ?? "Action"}
      description={meta?.description || undefined}
      width={480}
    >
      {meta && actionRequest ? (
        <ActionForm
          key={JSON.stringify(actionRequest)}
          meta={meta}
          prefill={actionRequest.prefill ?? {}}
          origin={actionRequest.origin ?? "ui"}
          locked={actionRequest.locked ?? []}
          onDone={closeAction}
        />
      ) : null}
    </Sheet>
  );
}
