"use client";

import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { useState } from "react";
import { fmtValue, LABELS, VALUE_LABELS } from "@/components/actions/ActionDialog";
import { PageHeader } from "@/components/ui/PageHeader";
import { Section } from "@/components/ui/Section";
import { Empty, ErrorState, Loading } from "@/components/ui/States";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { dateTime, humanize, plural } from "@/lib/format";
import { PERSONA_LABEL } from "@/lib/labels";
import { useOntologyMeta } from "@/lib/ontology/hooks";
import type { ObjectEdit } from "@/lib/ontology/types";

interface LogEntry {
  id: number;
  actionType: string;
  user: string;
  parameters: Record<string, unknown>;
  status: "APPLIED" | "REJECTED" | "FAILED";
  edits: ObjectEdit[] | null;
  message: string | null;
  origin: string;
  createdAt: string;
}

const ORIGIN: Record<string, string> = { ui: "App", "sar-draft": "SAR drafting", api: "API", seed: "Demo setup" };
/** Free-text parameters: shown in full only when a row is opened. */
const PROSE = ["note", "notes", "justification", "narrative", "citations", "citationsJson", "reason"];

const clip = (v: unknown, n = 240) => {
  const text = fmtValue(v);
  return text.length > n ? `${text.slice(0, n - 1)}…` : text;
};

/** The parameters that say what was acted on, in a line. */
export function summary(parameters: Record<string, unknown>): string {
  return Object.entries(parameters)
    .filter(([k, v]) => !PROSE.includes(k) && v !== null && v !== "" && String(v).length <= 80)
    .map(([k, v]) => `${LABELS[k] ?? humanize(k)}: ${VALUE_LABELS[String(v)] ?? fmtValue(v)}`)
    .join("; ");
}

export default function ActivityPage() {
  const { ready } = useAuth();
  const [actionType, setActionType] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const meta = useOntologyMeta();
  const log = useQuery<{ data: LogEntry[] }>({
    queryKey: ["action-log", actionType],
    queryFn: () => api(`/api/v2/ontology/actions/log?limit=200${actionType ? `&actionType=${actionType}` : ""}`),
    enabled: ready,
    refetchInterval: 15_000,
  });
  const name = (a: string) => meta.data?.actionTypes.find((t) => t.apiName === a)?.displayName ?? a;

  return (
    <div className="mx-auto max-w-[1200px]">
      <PageHeader
        title="Activity"
        actions={
          <select
            aria-label="Action type"
            value={actionType}
            onChange={(e) => setActionType(e.target.value)}
            className="h-9 rounded-[4px] border border-rule bg-sheet px-2 text-sm"
          >
            <option value="">All actions</option>
            {meta.data?.actionTypes.map((a) => (
              <option key={a.apiName} value={a.apiName}>
                {a.displayName}
              </option>
            ))}
          </select>
        }
      >
        Every action submitted against the Ontology, including rejected ones, with who submitted it, where it came from
        and exactly which objects changed.
      </PageHeader>
      <Section flush>
        {log.error ? (
          <div className="p-4">
            <ErrorState error={log.error} />
          </div>
        ) : null}
        {log.isLoading ? (
          <div className="px-4">
            <Loading />
          </div>
        ) : !log.data?.data.length ? (
          <div className="px-4">
            <Empty>No actions yet. Escalate or close an alert from the queue to start the record.</Empty>
          </div>
        ) : (
          <ul className="divide-y divide-rule-soft">
            {log.data.data.map((e) => (
              <li key={e.id}>
                <button
                  type="button"
                  onClick={() => setOpen(open === e.id ? null : e.id)}
                  aria-expanded={open === e.id}
                  className="grid w-full grid-cols-[110px_1fr_auto] items-baseline gap-4 px-4 py-2.5 text-left hover:bg-paper"
                >
                  <span className="text-[13px] text-muted">{dateTime(e.createdAt)}</span>
                  <span>
                    <span className="font-medium">{name(e.actionType)}</span>{" "}
                    <span className="text-ink-2">{summary(e.parameters)}</span>
                    <span className="block text-[12.5px] text-muted">
                      {PERSONA_LABEL[e.user] ?? e.user}, {ORIGIN[e.origin] ?? e.origin}
                      {e.status === "APPLIED" ? `, ${plural(e.edits?.length ?? 0, "object")} changed` : ""}
                    </span>
                  </span>
                  <span
                    className={clsx("text-[13px] font-medium", e.status === "APPLIED" ? "text-clear" : "text-risk")}
                  >
                    {e.status === "APPLIED" ? "Applied" : e.status === "REJECTED" ? "Rejected" : "Failed"}
                  </span>
                </button>
                {open === e.id ? (
                  <div className="space-y-2 bg-paper px-4 pb-3 pl-[142px] text-[13px]">
                    {e.message ? <p className="text-risk">{e.message}</p> : null}
                    {Object.entries(e.parameters)
                      .filter(([k, v]) => (PROSE.includes(k) || String(v).length > 80) && v)
                      .map(([k, v]) => (
                        <p key={k} className="max-w-[80ch]">
                          <span className="text-muted">{LABELS[k] ?? humanize(k)}: </span>
                          {clip(v, 400)}
                        </p>
                      ))}
                    {e.edits?.map((ed, i) => (
                      <div key={i}>
                        <div className="font-medium">
                          {ed.type === "addObject" ? "Created" : "Updated"} {ed.objectType} {ed.primaryKey}
                        </div>
                        <table className="mt-1 text-[12.5px]">
                          <tbody>
                            {ed.changedProperties.map((p) => (
                              <tr key={p}>
                                <td className="pr-4 text-muted">{p}</td>
                                <td className="pr-3 text-muted line-through decoration-rule">
                                  {ed.before ? clip(ed.before[p]) : ""}
                                </td>
                                <td className="max-w-[60ch] break-words">{clip(ed.after[p])}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ))}
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
