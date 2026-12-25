"use client";

import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { Section } from "@/components/ui/Section";
import { Empty, ErrorState, ListLoading, Loading, Pending } from "@/components/ui/States";
import { Tag } from "@/components/ui/Tag";
import { date, daysBetween, money, num } from "@/lib/format";
import { PERSONA_LABEL, TYPOLOGY } from "@/lib/labels";
import { useSearch } from "@/lib/ontology/hooks";
import type { Case } from "@/lib/ontology/types";
import { useSarStatus } from "@/lib/sar";

const ACTIVE = ["OPEN", "SAR_DRAFTING", "RETURNED", "PENDING_APPROVAL"];

function CaseTable({ rows, today, active }: { rows: Case[]; today?: string; active: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th>Case</th>
            <th>Customer</th>
            <th>Typology</th>
            <th className="num">Amount</th>
            <th>Status</th>
            <th>{active ? "SAR due" : "Filed"}</th>
            {active ? <th>Assignee</th> : null}
          </tr>
        </thead>
        <tbody>
          {rows.map((c) => {
            const left = active && today && c.sarDueDate ? daysBetween(today, c.sarDueDate) : null;
            return (
              <tr key={c.caseId}>
                <td className="whitespace-nowrap">
                  <Link href={`/cases/${c.caseId}`} className="font-medium hover:underline">
                    {c.caseId}
                  </Link>
                </td>
                <td>
                  <Link href={`/entities/${c.entityId}`} className="hover:underline">
                    {c.entityName}
                  </Link>
                </td>
                <td>{TYPOLOGY[c.typology ?? ""] ?? c.typology}</td>
                <td className="num">{money(c.suspiciousAmount)}</td>
                <td>
                  <Tag value={c.status} />
                </td>
                <td className="whitespace-nowrap">
                  {active ? (
                    <>
                      {date(c.sarDueDate)}
                      {left !== null ? (
                        <div
                          className={
                            left < 0
                              ? "text-[12.5px] text-risk"
                              : left <= 7
                                ? "text-[12.5px] text-watch"
                                : "text-[12.5px] text-muted"
                          }
                        >
                          {left < 0 ? `${-left} days overdue` : `${left} days left`}
                        </div>
                      ) : null}
                    </>
                  ) : (
                    <>
                      {date(c.sarFiledAt ?? c.closedAt)}
                      <div className="text-[12.5px] text-muted">{c.sarReference}</div>
                    </>
                  )}
                </td>
                {active ? (
                  <td>
                    {c.assignee ? (
                      (PERSONA_LABEL[c.assignee] ?? c.assignee)
                    ) : (
                      <span className="text-muted">Unassigned</span>
                    )}
                  </td>
                ) : null}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function CasesPage() {
  const { data: sar } = useSarStatus();
  const [historyPages, setHistoryPages] = useState(1);
  const active = useSearch("Case", {
    where: { status: { $in: ACTIVE } },
    orderBy: { sarDueDate: "asc" },
    pageSize: 100,
  });
  const closed = useSearch("Case", {
    where: { status: { $in: ["SAR_FILED", "CLOSED_NO_SAR"] } },
    orderBy: { closedAt: "desc" },
    pageSize: 25 * historyPages,
  });
  const awaiting = (active.data?.data ?? []).filter((c) => c.status === "PENDING_APPROVAL").length;
  return (
    <>
      <PageHeader title="Cases">
        {/* Rendered while loading too, with placeholders, so the sections below do not shift when data arrives. */}
        {active.error ? null : (
          <p aria-busy={!active.data}>
            {active.data ? num(active.data.totalCount) : <Pending ch={2} />} active case
            {active.data?.totalCount === 1 ? "" : "s"}, {active.data ? awaiting : <Pending ch={2} />} awaiting the BSA
            officer's approval. A SAR is due 30 days after the suspicious activity was detected.
          </p>
        )}
      </PageHeader>
      <Section title="Active" flush>
        {active.isPending ? <ListLoading /> : null}
        {active.error ? <ErrorState error={active.error} /> : null}
        {active.data && !active.data.data.length ? (
          <Empty>No active cases. Escalate an alert from the queue to open one.</Empty>
        ) : null}
        {active.data?.data.length ? <CaseTable rows={active.data.data} today={sar?.businessDate} active /> : null}
      </Section>
      {/* Shown once the active list has settled: growing it would otherwise push this section down. */}
      {active.isPending ? null : (
        <Section
          title="Closed and filed"
          aside="including cases migrated from the legacy case system"
          flush
          className="mt-5"
        >
          {closed.data ? <CaseTable rows={closed.data.data} active={false} /> : <Loading />}
          {closed.data && closed.data.data.length < closed.data.totalCount ? (
            <div className="border-t border-rule-soft p-3">
              <Button size="sm" onClick={() => setHistoryPages((p) => p + 1)}>
                Show 25 more of {num(closed.data.totalCount - closed.data.data.length)}
              </Button>
            </div>
          ) : null}
        </Section>
      )}
    </>
  );
}
