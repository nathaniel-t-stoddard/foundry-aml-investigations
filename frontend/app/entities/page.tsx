"use client";

import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { PageHeader } from "@/components/ui/PageHeader";
import { ScoreBar } from "@/components/ui/ScoreBar";
import { Section } from "@/components/ui/Section";
import { Empty, ErrorState, Loading } from "@/components/ui/States";
import { Tag } from "@/components/ui/Tag";
import { money, num } from "@/lib/format";
import { useSearch } from "@/lib/ontology/hooks";

export default function EntitiesPage() {
  const [q, setQ] = useState("");
  const query = useDeferredValue(q.trim());
  const where = query ? { displayName: { $containsAnyTerm: query } } : {};
  const res = useSearch("Entity", { where, orderBy: { currentModelScore: "desc" }, pageSize: 100 });
  return (
    <>
      <PageHeader title="Customers">
        <p>
          Each customer here is an entity resolved from records in four source systems. Ordered by the latest
          alert-model score, so the customers most worth a look come first.
        </p>
      </PageHeader>
      <Section
        title={res.data ? `${num(res.data.totalCount)} customers` : "Customers"}
        flush
        aside={
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search by name"
            aria-label="Search customers by name"
            className="h-8 w-56 rounded-[4px] border border-rule bg-sheet px-2.5 text-[14px] text-ink"
          />
        }
      >
        {res.isLoading ? <Loading /> : null}
        {res.error ? <ErrorState error={res.error} /> : null}
        {res.data && !res.data.data.length ? <Empty>No customer matches “{query}”.</Empty> : null}
        {res.data?.data.length ? (
          <div className="overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th>Location</th>
                  <th className="num">Records</th>
                  <th className="num">Received</th>
                  <th>Latest score</th>
                  <th>Flags</th>
                </tr>
              </thead>
              <tbody>
                {res.data.data.map((e) => (
                  <tr key={e.entityId}>
                    <td>
                      <Link href={`/entities/${e.entityId}`} className="font-medium hover:underline">
                        {e.displayName}
                      </Link>
                      <div className="text-[12.5px] text-muted">
                        {e.entityType === "BUSINESS" ? "Business" : "Individual"}
                      </div>
                    </td>
                    <td>{[e.city, e.state].filter(Boolean).join(", ")}</td>
                    <td className="num">{e.recordCount}</td>
                    <td className="num">{money(e.totalIn)}</td>
                    <td>
                      <ScoreBar value={e.currentModelScore} />
                    </td>
                    <td className="space-x-1">
                      {(e.openAlertCount ?? 0) > 0 ? (
                        <Tag
                          tone="watch"
                          label={`${e.openAlertCount} open alert${e.openAlertCount === 1 ? "" : "s"}`}
                        />
                      ) : null}
                      {(e.priorSarCount ?? 0) > 0 ? (
                        <Tag tone="done" label={`${e.priorSarCount} prior SAR${e.priorSarCount === 1 ? "" : "s"}`} />
                      ) : null}
                      {(e.openWatchlistHits ?? 0) > 0 ? <Tag tone="risk" label="Watchlist hit" /> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Section>
    </>
  );
}
