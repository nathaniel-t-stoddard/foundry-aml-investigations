"use client";

import clsx from "clsx";
import Link from "next/link";
import { useState } from "react";
import { WeightBars } from "@/components/charts/Charts";
import { useUi } from "@/components/shell/ui-context";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { Section } from "@/components/ui/Section";
import { Empty, ErrorState, ListLoading, Loading, Pending } from "@/components/ui/States";
import { Tag } from "@/components/ui/Tag";
import { date, num, pct } from "@/lib/format";
import { PERSONA_LABEL, SOURCE_SYSTEM } from "@/lib/labels";
import { useObject, useSearch } from "@/lib/ontology/hooks";
import type { MatchCandidate, SourceRecord } from "@/lib/ontology/types";

const FIELDS: { key: keyof SourceRecord; label: string }[] = [
  { key: "nameRaw", label: "Name as entered" },
  { key: "dob", label: "Date of birth" },
  { key: "taxIdMasked", label: "Tax ID" },
  { key: "addressLine", label: "Address" },
  { key: "city", label: "City" },
  { key: "zip5", label: "ZIP" },
  { key: "phone", label: "Phone" },
  { key: "email", label: "Email" },
  { key: "recordCreated", label: "Record created" },
];

function Records({ left, right }: { left: string; right: string }) {
  const l = useObject("SourceRecord", left);
  const r = useObject("SourceRecord", right);
  if (l.error || r.error) return <ErrorState error={l.error ?? r.error} />;
  const a = l.data;
  const b = r.data;
  if (!a || !b) return <Loading />;
  return (
    <table className="w-full border-y border-rule-soft text-[14px]">
      <thead>
        <tr className="text-left text-[13px] text-muted">
          <th className="w-32" />
          <th className="py-2 font-medium">
            {a.sourceRecordId}{" "}
            <span className="font-normal">in {SOURCE_SYSTEM[a.sourceSystem ?? ""] ?? a.sourceSystem}</span>
          </th>
          <th className="py-2 font-medium">
            {b.sourceRecordId}{" "}
            <span className="font-normal">in {SOURCE_SYSTEM[b.sourceSystem ?? ""] ?? b.sourceSystem}</span>
          </th>
        </tr>
      </thead>
      <tbody className="divide-y divide-rule-soft">
        {FIELDS.map(({ key, label }) => {
          const va = a[key] === null || a[key] === undefined ? null : String(a[key]);
          const vb = b[key] === null || b[key] === undefined ? null : String(b[key]);
          const differ = va !== null && vb !== null && va.toLowerCase() !== vb.toLowerCase();
          return (
            <tr key={key}>
              <th scope="row" className="py-1.5 pr-3 text-left font-normal text-muted">
                {label}
              </th>
              <td className={clsx("py-1.5 pr-3 break-words", differ && "text-risk")}>
                {va ?? <span className="text-muted">blank</span>}
              </td>
              <td className={clsx("py-1.5 break-words", differ && "text-risk")}>
                {vb ?? <span className="text-muted">blank</span>}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function CandidateDetail({ c }: { c: MatchCandidate }) {
  const { openAction } = useUi();
  const person = c.partyType === "PERSON";
  const weights = [
    { label: "Prior", value: c.weightPrior, detail: "how rare a true match is before looking" },
    ...(person
      ? [
          { label: "First name", value: c.weightFirstNameCanonical, detail: "nicknames mapped (Bill to William)" },
          { label: "Last name", value: c.weightLastName },
          { label: "Date of birth", value: c.weightDob },
        ]
      : [{ label: "Business name", value: c.weightBusinessName }]),
    { label: "Tax ID", value: c.weightTaxId },
    { label: "Location", value: c.weightLocation },
    { label: "Phone", value: c.weightPhone },
    { label: "Email", value: c.weightEmail },
  ];
  return (
    <div className="space-y-5 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="doc-title text-[23px]">
            {c.nameL} and {c.nameR}
          </h2>
          <p className="mt-1 text-[13.5px] text-muted">
            Splink gives a {pct(c.matchProbability, 1)} chance these are the same {person ? "person" : "business"}{" "}
            (match weight {c.matchWeight?.toFixed(1)}). The pipeline{" "}
            {c.modelOutcome === "LINKED" ? "linked them" : "kept them apart"}.
          </p>
        </div>
        <Tag value={c.status} />
      </div>
      <Records left={c.recordL ?? ""} right={c.recordR ?? ""} />
      <div>
        <h3 className="mb-2 text-[13.5px] font-semibold">Evidence for and against, in bits</h3>
        <WeightBars rows={weights} />
      </div>
      {c.status === "PENDING" ? (
        <div className="space-y-2 border-t border-rule-soft pt-4">
          <Button
            variant="primary"
            onClick={() =>
              openAction({
                action: "reviewMatchCandidate",
                prefill: { candidate: c.candidateId },
                locked: ["candidate"],
              })
            }
          >
            Decide this pair
          </Button>
          <p className="text-[13px] text-muted">
            Decisions are written back to the pipeline and take effect at the next build: a match merges the two
            customers, a non-match keeps them apart even if the model disagrees.
          </p>
        </div>
      ) : (
        <p className="border-t border-rule-soft pt-4 text-[14px]">
          Decided <strong>{c.decision === "MATCH" ? "same customer" : "different customers"}</strong> by{" "}
          {PERSONA_LABEL[c.reviewedBy ?? ""] ?? c.reviewedBy}{" "}
          {c.reviewedAt ? `on ${date(c.reviewedAt)}` : "(steward decision from the legacy MDM)"}
          {c.reviewNote ? `: ${c.reviewNote}` : "."}
        </p>
      )}
      <p className="text-[13px]">
        Current customers:{" "}
        <Link href={`/entities/${c.entityL}`} className="underline">
          {c.entityL}
        </Link>
        {c.entityL !== c.entityR ? (
          <>
            {" and "}
            <Link href={`/entities/${c.entityR}`} className="underline">
              {c.entityR}
            </Link>
          </>
        ) : (
          " (already one customer)"
        )}
      </p>
    </div>
  );
}

export default function MatchingPage() {
  const [view, setView] = useState<"PENDING" | "DECIDED">("PENDING");
  const [selected, setSelected] = useState<string | null>(null);
  const res = useSearch("MatchCandidate", {
    where: { status: view },
    orderBy: { matchProbability: "desc" },
    pageSize: 200,
  });
  const rows = res.data?.data ?? [];
  const c = rows.find((r) => r.candidateId === selected) ?? rows[0];
  return (
    <>
      <PageHeader title="Record matching">
        <p>
          Pairs of records the entity-resolution model was unsure about, between 20% and 95% likely to be the same
          customer. A data steward's decision overrides the model at the next pipeline build.
          {/* A placeholder while loading keeps the line count, so the grid below does not shift. */}
          {view !== "PENDING" ? null : res.data ? (
            ` ${num(res.data.totalCount)} pairs are waiting.`
          ) : res.isPending ? (
            <>
              {" "}
              <Pending ch={3} /> pairs are waiting.
            </>
          ) : null}
        </p>
      </PageHeader>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,4fr)_minmax(0,5fr)]">
        <Section
          title="Record pairs"
          flush
          aside={
            <fieldset className="flex gap-1" aria-label="Show pairs">
              {(["PENDING", "DECIDED"] as const).map((v) => (
                <button
                  key={v}
                  type="button"
                  aria-pressed={view === v}
                  onClick={() => {
                    setView(v);
                    setSelected(null);
                  }}
                  className={clsx(
                    "rounded-[4px] px-2 py-0.5 text-[13px]",
                    view === v ? "bg-ink text-white" : "text-ink-2 hover:bg-rule-soft",
                  )}
                >
                  {v === "PENDING" ? "Waiting" : "Decided"}
                </button>
              ))}
            </fieldset>
          }
        >
          {res.isPending ? <ListLoading /> : null}
          {res.error ? <ErrorState error={res.error} /> : null}
          {res.data && !rows.length ? <Empty>No pairs here.</Empty> : null}
          {rows.length ? (
            <div className="max-h-[calc(100dvh-15rem)] overflow-y-auto">
              <table className="data-table" aria-label="Record pairs">
                <thead className="sticky top-0 bg-sheet">
                  <tr>
                    <th>Records</th>
                    <th>Systems</th>
                    <th className="num">Same customer</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr
                      key={r.candidateId}
                      className="queue-row"
                      aria-selected={r.candidateId === c?.candidateId}
                      tabIndex={0}
                      onClick={() => setSelected(r.candidateId)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setSelected(r.candidateId);
                        }
                      }}
                    >
                      <td>
                        <div className="font-medium">{r.nameL}</div>
                        <div className="font-medium">{r.nameR}</div>
                      </td>
                      <td className="text-[13px] text-muted">
                        {r.systemL} and {r.systemR}
                      </td>
                      <td className="num">{pct(r.matchProbability)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </Section>
        <section className="sheet min-w-0" aria-label="Selected pair">
          {c ? <CandidateDetail c={c} /> : <Empty>Select a pair.</Empty>}
        </section>
      </div>
    </>
  );
}
