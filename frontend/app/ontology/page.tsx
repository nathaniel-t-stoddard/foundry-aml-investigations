"use client";

import clsx from "clsx";
import { useState } from "react";
import { PageHeader } from "@/components/ui/PageHeader";
import { Section } from "@/components/ui/Section";
import { ErrorState, Loading } from "@/components/ui/States";
import { num } from "@/lib/format";
import { type ObjectTypeMeta, useOntologyMeta, useSearch } from "@/lib/ontology/hooks";

function Sample({ ot }: { ot: ObjectTypeMeta }) {
  const { data } = useSearch(ot.apiName, { pageSize: 5 });
  const cols = ot.properties.slice(0, 7).map((p) => p.apiName);
  return (
    <div>
      <div className="mb-1.5 text-[13px] text-muted">
        {data ? `${num(data.totalCount)} objects; first 5 shown` : "…"}
      </div>
      <div className="overflow-x-auto rounded-[4px] border border-rule">
        <table className="data-table text-[13px]">
          <thead>
            <tr>
              {cols.map((c) => (
                <th key={c}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data?.data.map((o) => (
              <tr key={o.$primaryKey}>
                {cols.map((c) => (
                  <td key={c} className="whitespace-nowrap">
                    {String((o as unknown as Record<string, unknown>)[c] ?? "–")}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function OntologyPage() {
  const { data, isLoading, error } = useOntologyMeta();
  const [selected, setSelected] = useState("Alert");
  const ot = data?.objectTypes.find((o) => o.apiName === selected);
  const actions = data?.actionTypes.filter((a) => a.parameters.some((p) => p.objectType === selected)) ?? [];

  return (
    <div className="mx-auto max-w-[1500px]">
      <PageHeader title="Ontology">
        The semantic layer every screen and the SAR drafter read through: object types backed by pipeline datasets, the
        links between them, the functions that compute over them, and the actions allowed to change them. Defined in
        foundry/ontology/ontology.yaml.
      </PageHeader>
      {error ? <ErrorState error={error} /> : null}
      {isLoading || !data ? (
        <Loading />
      ) : (
        <div className="grid gap-4 lg:grid-cols-[240px_minmax(0,1fr)]">
          <nav aria-label="Object types" className="sheet h-fit p-1.5">
            {data.objectTypes.map((o) => (
              <button
                key={o.apiName}
                type="button"
                onClick={() => setSelected(o.apiName)}
                aria-current={selected === o.apiName}
                className={clsx(
                  "flex w-full items-baseline justify-between rounded-[4px] px-3 py-2 text-left",
                  selected === o.apiName ? "bg-ink text-white" : "hover:bg-rule-soft",
                )}
              >
                <span className="font-medium">{o.displayName}</span>
                <span className={clsx("text-[12px]", selected === o.apiName ? "text-[#c9d1cc]" : "text-muted")}>
                  {o.properties.length} props
                </span>
              </button>
            ))}
            <div className="mt-2 border-t border-rule px-3 pt-2 pb-1 text-[12.5px] text-muted">
              {data.actionTypes.length} action types, {data.functions.length} functions
            </div>
          </nav>
          {ot ? (
            <div className="space-y-4">
              <Section title={ot.displayName} aside={`backed by ${ot.backingDataset}`}>
                <p className="text-[14px] text-ink-2">{ot.description}</p>
                <div className="mt-3">
                  <Sample ot={ot} />
                </div>
              </Section>
              <div className="grid gap-4 xl:grid-cols-2">
                <Section title="Properties" aside={`primary key ${ot.primaryKey}`} flush>
                  <div className="max-h-[420px] overflow-y-auto">
                    <table className="data-table text-[13px]">
                      <thead className="sticky top-0 bg-sheet">
                        <tr>
                          <th>API name</th>
                          <th>Type</th>
                          <th>Dataset column</th>
                        </tr>
                      </thead>
                      <tbody>
                        {ot.properties.map((p) => (
                          <tr key={p.apiName} title={p.description ?? undefined}>
                            <td className="font-medium">{p.apiName}</td>
                            <td className="text-muted">{p.dataType}</td>
                            <td className="text-muted">{p.column}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Section>
                <div className="space-y-4">
                  <Section title="Links">
                    <ul className="space-y-1.5 text-[14px]">
                      {ot.links.map((l) => (
                        <li key={l.apiName} className="flex items-baseline justify-between gap-3">
                          <span>
                            <span className="font-medium">{l.apiName}</span> <span className="text-muted">to</span>{" "}
                            <button type="button" className="underline" onClick={() => setSelected(l.targetObjectType)}>
                              {l.targetObjectType}
                            </button>
                          </span>
                          <span className="text-[12.5px] text-muted">{l.cardinality === "ONE" ? "one" : "many"}</span>
                        </li>
                      ))}
                    </ul>
                  </Section>
                  <Section title="Actions that edit it">
                    {actions.length ? (
                      <ul className="space-y-2.5 text-[14px]">
                        {actions.map((a) => (
                          <li key={a.apiName}>
                            <div className="font-medium">{a.displayName}</div>
                            <div className="text-[13px] text-muted">
                              {a.parameters.map((p) => `${p.name}${p.required ? "" : "?"}`).join(", ")}
                            </div>
                            {a.submissionCriteria.length ? (
                              <div className="text-[12.5px] text-ink-2">Checks: {a.submissionCriteria.join(" ")}</div>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-[14px] text-muted">Read-only: changed only by pipeline builds.</p>
                    )}
                  </Section>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
