"use client";

import clsx from "clsx";
import { Check, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { NarrativeView } from "@/components/case/NarrativeView";
import { useUi } from "@/components/shell/ui-context";
import { Button } from "@/components/ui/Button";
import { Section } from "@/components/ui/Section";
import { Empty, ErrorState, Loading } from "@/components/ui/States";
import { Tag } from "@/components/ui/Tag";
import { useAuth } from "@/lib/auth";
import { citedLabels } from "@/lib/citations";
import { date, dateTime, money } from "@/lib/format";
import { PERSONA_LABEL, TYPOLOGY } from "@/lib/labels";
import { getOntologyClient } from "@/lib/ontology";
import { useApplyAction, useFunction, useObject, useSearch } from "@/lib/ontology/hooks";
import type { Case, Evidence } from "@/lib/ontology/types";
import { type NarrativeValidation, type SarDraft, useDraftSar } from "@/lib/sar";

const ACTIVE = ["OPEN", "SAR_DRAFTING", "RETURNED", "PENDING_APPROVAL"];
const DRAFTABLE = ["OPEN", "SAR_DRAFTING", "RETURNED"];

interface Deadline {
  today: string;
  dueDate: string | null;
  daysRemaining: number | null;
  status: string;
}
interface TimelineEvent {
  at: string;
  kind: "activity" | "action";
  label?: string;
  title?: string;
  amount?: number | null;
  evidenceKind?: string;
  actionType?: string;
  user?: string;
  message?: string | null;
}

type DraftSource = "AI_DRAFT" | "AI_DRAFT_EDITED" | "TEMPLATE" | "MANUAL";

function Exhibits({
  evidence,
  marked,
  cited,
  onPoint,
  refs,
}: {
  evidence: Evidence[];
  marked: Set<string>;
  cited: Set<string>;
  onPoint: (label: string | null) => void;
  refs: React.RefObject<Map<string, HTMLLIElement>>;
}) {
  return (
    <ol className="divide-y divide-rule-soft" aria-label="Exhibits">
      {evidence.map((e) => {
        const label = `E${e.seq}`;
        return (
          <li
            key={e.evidenceId}
            ref={(el) => {
              if (el) refs.current.set(label, el);
              else refs.current.delete(label);
            }}
            onMouseEnter={() => onPoint(label)}
            onMouseLeave={() => onPoint(null)}
            className={clsx("grid grid-cols-[2.6rem_1fr] gap-2 px-3 py-2.5", marked.has(label) && "marked")}
          >
            <span
              className={clsx(
                "num mt-0.5 h-fit rounded-[3px] border px-1 text-center text-[11.5px] leading-[17px] font-semibold",
                cited.has(label) ? "border-ink-2 text-ink" : "border-rule text-muted",
              )}
              title={cited.has(label) ? "Cited in the narrative" : "Not cited yet"}
            >
              {label}
            </span>
            <div className="min-w-0">
              <div className="text-[13.5px] font-semibold">
                {e.refObjectType === "Entity" ? (
                  <Link href={`/entities/${e.refPrimaryKey}`} className="hover:underline">
                    {e.title}
                  </Link>
                ) : e.refObjectType === "Alert" ? (
                  <Link href={`/?alert=${e.refPrimaryKey}`} className="hover:underline">
                    {e.title}
                  </Link>
                ) : (
                  e.title
                )}
              </div>
              <p className="mt-0.5 font-serif text-[14px] leading-snug break-words text-ink-2">{e.summary}</p>
              <div className="mt-0.5 text-[12px] text-muted">
                {e.amount !== null ? `${money(e.amount, 2)}, ` : ""}
                {date(e.occurredAt)}, added by {PERSONA_LABEL[e.addedBy ?? ""] ?? e.addedBy}
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function Checks({ v, busy }: { v: NarrativeValidation | undefined; busy: boolean }) {
  if (!v) return <Loading label="Checking" />;
  const errors = v.issues.filter((i) => i.severity === "ERROR");
  const warnings = v.issues.filter((i) => i.severity === "WARNING");
  return (
    <div className={clsx("space-y-3 text-[13.5px]", busy && "opacity-60")} aria-live="polite">
      <p className={clsx("flex items-center gap-1.5 font-semibold", v.valid ? "text-clear" : "text-risk")}>
        {v.valid ? <Check size={16} aria-hidden /> : <TriangleAlert size={16} aria-hidden />}
        {v.valid
          ? "Every paragraph is supported by cited evidence"
          : `${errors.length} problem${errors.length === 1 ? "" : "s"} to fix before submitting`}
      </p>
      <dl className="grid grid-cols-2 gap-2">
        <div>
          <dt className="text-muted">Paragraphs cited</dt>
          <dd className="num font-medium">
            {v.cited_paragraphs} of {v.paragraphs}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Amounts grounded</dt>
          <dd className="num font-medium">
            {v.amounts_grounded} of {v.amounts_checked}
          </dd>
        </div>
      </dl>
      {[...errors, ...warnings].length ? (
        <ul className="space-y-1.5">
          {[...errors, ...warnings].map((i, k) => (
            <li key={k} className={i.severity === "ERROR" ? "text-risk" : "text-watch"}>
              {i.paragraph ? <span className="font-medium">Paragraph {i.paragraph}: </span> : null}
              {i.message}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function Timeline({ caseId }: { caseId: string }) {
  const t = useFunction<{ events: TimelineEvent[] }>("caseTimeline", { caseId });
  if (t.error) return <ErrorState error={t.error} />;
  if (!t.data) return <Loading />;
  const events = [...t.data.events].reverse();
  return (
    <ol className="space-y-2.5 text-[13.5px]">
      {events.slice(0, 40).map((e, i) => (
        <li key={i} className="grid grid-cols-[4.8rem_1fr] gap-2">
          <span className="num text-[12.5px] text-muted">{dateTime(e.at)}</span>
          {e.kind === "action" ? (
            <span>
              <span className="font-medium">{PERSONA_LABEL[e.user ?? ""] ?? e.user}</span> {actionVerb(e.actionType)}
              {e.message ? <span className="block text-[12.5px] text-muted">{e.message}</span> : null}
            </span>
          ) : (
            <span>
              <span className="num mr-1 text-[12px] font-semibold text-muted">{e.label}</span>
              {e.title}
            </span>
          )}
        </li>
      ))}
    </ol>
  );
}

function actionVerb(a?: string) {
  const verbs: Record<string, string> = {
    escalateAlert: "escalated an alert",
    addCaseEvidence: "added evidence",
    assignCase: "assigned the case",
    saveSarDraft: "saved the narrative",
    submitSarForApproval: "submitted the SAR for approval",
    returnSarForRework: "returned the SAR for rework",
    fileSar: "approved and filed the SAR",
    closeCaseNoSar: "closed the case without filing",
  };
  return verbs[a ?? ""] ?? a;
}

function FiledStamp({ c }: { c: Case }) {
  return (
    <div className="inline-block rotate-[-1.5deg] rounded-[4px] border-[3px] border-double border-risk px-3 py-1.5 text-risk">
      <div className="text-[15px] font-bold">SAR filed</div>
      <div className="num text-[13px]">
        {c.sarReference}, {date(c.sarFiledAt ?? c.closedAt)}
      </div>
    </div>
  );
}

export function CaseWorkspace() {
  const { id } = useParams<{ id: string }>();
  const { can, user } = useAuth();
  const { openAction } = useUi();
  const kase = useObject("Case", id);
  const ev = useSearch("Evidence", { where: { caseId: id }, orderBy: { seq: "asc" }, pageSize: 200 });
  const deadline = useFunction<Deadline>("sarDeadline", { caseId: id });
  const drafter = useDraftSar(id);
  const save = useApplyAction();

  const c = kase.data;
  const [text, setText] = useState<string | null>(null);
  const [source, setSource] = useState<DraftSource>("MANUAL");
  const [draft, setDraft] = useState<SarDraft | null>(null);
  const [mode, setMode] = useState<"read" | "edit">("read");
  const [pointCite, setPointCite] = useState<string[] | null>(null);
  const [pointExhibit, setPointExhibit] = useState<string | null>(null);
  const [validation, setValidation] = useState<NarrativeValidation | undefined>();
  const [checking, setChecking] = useState(false);
  const exhibitRefs = useRef(new Map<string, HTMLLIElement>());

  const narrative = text ?? c?.sarNarrative ?? "";
  const dirty = text !== null && text !== (c?.sarNarrative ?? "");
  const cited = useMemo(() => citedLabels(narrative), [narrative]);
  const marked = useMemo(() => new Set(pointCite ?? (pointExhibit ? [pointExhibit] : [])), [pointCite, pointExhibit]);

  // Validate as the investigator writes, with the same server function the submit check uses.
  useEffect(() => {
    if (!c) return;
    if (!narrative.trim()) {
      setValidation(undefined);
      return;
    }
    setChecking(true);
    // A newer edit supersedes this check: its timer is cleared, and if the request is already in
    // flight, its answer is dropped so a slow response for older text never overwrites a newer one.
    let current = true;
    const handle = setTimeout(async () => {
      try {
        const client = await getOntologyClient();
        const result = await client.executeFunction<NarrativeValidation>("validateSarNarrative", {
          caseId: c.caseId,
          narrative,
        });
        if (current) setValidation(result);
      } finally {
        if (current) setChecking(false);
      }
    }, 350);
    return () => {
      current = false;
      clearTimeout(handle);
    };
  }, [c, narrative]);

  if (kase.error) return <ErrorState error={kase.error} />;
  if (!c) return <Loading label="Opening the case" />;

  const status = c.status ?? "";
  const editable = DRAFTABLE.includes(status) && can("senior_investigator");
  const senior = can("senior_investigator");
  const officer = can("bsa_officer");
  const evidence = ev.data?.data ?? [];

  const loadDraft = async () => {
    const d = await drafter.mutateAsync();
    setDraft(d);
    setText(d.narrative);
    setSource(d.source === "MODEL" ? "AI_DRAFT" : "TEMPLATE");
    setMode("read");
  };
  const citationsJson = () =>
    draft && source !== "MANUAL" ? draft.citationsJson : JSON.stringify({ source, labels: [...cited] });
  const saveDraft = () =>
    save.mutate(
      {
        action: "saveSarDraft",
        parameters: { case: c.caseId, narrative, citations: citationsJson(), draftSource: source },
      },
      { onSuccess: () => setText(null) },
    );
  const openCite = (labels: string[]) =>
    exhibitRefs.current.get(labels[0] ?? "")?.scrollIntoView({ block: "nearest", behavior: "smooth" });

  return (
    <>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-[80ch]">
          <p className="text-[13.5px] text-muted">
            <Link href="/cases" className="hover:underline">
              Cases
            </Link>{" "}
            / {c.caseId}
          </p>
          <h1 className="doc-title mt-1 text-[30px]">
            <Link href={`/entities/${c.entityId}`} className="hover:underline">
              {c.entityName}
            </Link>
          </h1>
          <p className="mt-1.5 text-[15px] text-ink-2">
            {TYPOLOGY[c.typology ?? ""] ?? c.typology}, {money(c.suspiciousAmount)} of suspicious activity between{" "}
            {date(c.activityStart)} and {date(c.activityEnd)}. Opened {date(c.openedAt)} by{" "}
            {PERSONA_LABEL[c.openedBy ?? ""] ?? c.openedBy ?? "the legacy system"}
            {c.assignee ? `, assigned to ${PERSONA_LABEL[c.assignee] ?? c.assignee}` : ", unassigned"}.
          </p>
        </div>
        <div className="flex flex-col items-end gap-2">
          {status === "SAR_FILED" ? <FiledStamp c={c} /> : <Tag value={status} className="text-[13.5px]" />}
          {deadline.data && ACTIVE.includes(status) ? (
            <p
              className={clsx(
                "text-[13.5px]",
                deadline.data.status === "OVERDUE"
                  ? "text-risk"
                  : deadline.data.status === "DUE_SOON"
                    ? "text-watch"
                    : "text-muted",
              )}
            >
              SAR due {date(deadline.data.dueDate)},{" "}
              {deadline.data.daysRemaining !== null && deadline.data.daysRemaining >= 0
                ? `${deadline.data.daysRemaining} days left`
                : `${Math.abs(deadline.data.daysRemaining ?? 0)} days overdue`}
            </p>
          ) : null}
        </div>
      </div>

      {c.reviewComments && status === "RETURNED" ? (
        <div className="mb-4 rounded-[4px] border border-risk/30 bg-risk-wash px-4 py-2.5 text-[14px]">
          <span className="font-semibold text-risk">Returned by the BSA officer: </span>
          {c.reviewComments}
        </div>
      ) : null}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] 2xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)_minmax(0,4fr)]">
        <Section
          title="Exhibits"
          aside={`${evidence.length} items`}
          flush
          className="lg:sticky lg:top-4 lg:row-span-2 lg:max-h-[calc(100dvh-2rem)] lg:self-start lg:overflow-hidden 2xl:row-span-1"
        >
          <div className="overflow-y-auto lg:max-h-[calc(100dvh-9rem)]">
            {ev.isLoading ? <Loading /> : null}
            <Exhibits evidence={evidence} marked={marked} cited={cited} onPoint={setPointExhibit} refs={exhibitRefs} />
          </div>
          {ACTIVE.includes(status) && senior ? (
            <div className="border-t border-rule-soft p-3">
              <Button
                size="sm"
                onClick={() => openAction({ action: "addCaseEvidence", prefill: { case: c.caseId }, locked: ["case"] })}
              >
                Add a transaction as evidence
              </Button>
            </div>
          ) : null}
        </Section>

        <Section
          title="SAR narrative"
          aside={
            narrative ? (
              <div className="flex gap-1" role="tablist" aria-label="Narrative view">
                {(["read", "edit"] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    role="tab"
                    aria-selected={mode === m}
                    disabled={m === "edit" && !editable}
                    onClick={() => setMode(m)}
                    className={clsx(
                      "rounded-[4px] px-2 py-0.5 text-[13px] disabled:opacity-40",
                      mode === m ? "bg-ink text-white" : "text-ink-2 hover:bg-rule-soft",
                    )}
                  >
                    {m === "read" ? "Read with citations" : "Edit"}
                  </button>
                ))}
              </div>
            ) : null
          }
        >
          {draft ? (
            <div className="mb-4 rounded-[4px] border border-rule bg-paper px-3 py-2 text-[13.5px] text-ink-2">
              {draft.source === "MODEL" ? (
                <>
                  Drafted by {draft.model} from the exhibits ({draft.latencyMs.toLocaleString()} ms). Read every
                  sentence against its exhibits before saving.
                </>
              ) : (
                (draft.note ?? "Template draft built from the exhibits.")
              )}
              {draft.instructionLikeEvidence.length ? (
                <p className="mt-1 font-medium text-risk">
                  Instruction-like text found in {draft.instructionLikeEvidence.join(", ")} was treated as evidence only
                  and not followed.
                </p>
              ) : null}
              {draft.openQuestions.length ? (
                <div className="mt-1.5">
                  <span className="font-medium">Open questions for the investigator:</span>
                  <ul className="list-disc pl-5">
                    {draft.openQuestions.map((q) => (
                      <li key={q}>{q}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          ) : null}

          {!narrative && mode === "read" ? (
            <Empty>
              No narrative yet.{" "}
              {editable
                ? "Draft one from the exhibits, or start writing; every paragraph must cite at least one exhibit, like [E2]."
                : "A senior investigator writes the narrative."}
            </Empty>
          ) : mode === "read" ? (
            <NarrativeView
              narrative={narrative}
              issues={validation?.issues ?? []}
              marked={marked}
              onPoint={setPointCite}
              onOpen={openCite}
            />
          ) : (
            <textarea
              value={narrative}
              onChange={(e) => {
                setText(e.target.value);
                if (source === "AI_DRAFT") setSource("AI_DRAFT_EDITED");
              }}
              aria-label="SAR narrative"
              className="prose-doc min-h-[32rem] w-full rounded-[4px] border border-rule bg-sheet p-3 text-[15px]"
              placeholder={"Subject:\n\nName the subject and cite the profile exhibit [E1]."}
            />
          )}

          {editable ? (
            <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-rule-soft pt-3">
              <Button onClick={loadDraft} disabled={drafter.isPending}>
                {drafter.isPending ? "Drafting…" : narrative ? "Redraft from exhibits" : "Draft from exhibits"}
              </Button>
              {!narrative ? (
                <Button variant="ghost" onClick={() => setMode("edit")}>
                  Write by hand
                </Button>
              ) : null}
              <Button variant="primary" onClick={saveDraft} disabled={!dirty || save.isPending || !narrative.trim()}>
                {save.isPending ? "Saving…" : "Save narrative"}
              </Button>
              {dirty ? <span className="text-[13px] text-muted">Unsaved changes</span> : null}
              {save.error ? <span className="text-[13px] text-risk">{save.error.message}</span> : null}
              {drafter.error ? <span className="text-[13px] text-risk">{drafter.error.message}</span> : null}
            </div>
          ) : null}
        </Section>

        <div className="space-y-5 lg:col-start-2 2xl:col-start-3 2xl:row-start-1">
          <Section title="Validation">
            {narrative ? (
              <Checks v={validation} busy={checking} />
            ) : (
              <Empty>Checks run as soon as there is a narrative.</Empty>
            )}
          </Section>

          {ACTIVE.includes(status) ? (
            <Section title="Next step">
              <div className="flex flex-col items-start gap-2">
                {DRAFTABLE.includes(status) ? (
                  <>
                    <Button
                      variant="primary"
                      disabled={!senior || dirty || !c.sarNarrative}
                      onClick={() =>
                        openAction({ action: "submitSarForApproval", prefill: { case: c.caseId }, locked: ["case"] })
                      }
                    >
                      Submit for approval
                    </Button>
                    {dirty ? <p className="text-[13px] text-muted">Save the narrative first.</p> : null}
                    <Button
                      variant="danger"
                      disabled={!senior}
                      onClick={() =>
                        openAction({ action: "closeCaseNoSar", prefill: { case: c.caseId }, locked: ["case"] })
                      }
                    >
                      Close without filing
                    </Button>
                  </>
                ) : null}
                {status === "PENDING_APPROVAL" ? (
                  <>
                    <p className="text-[13.5px]">
                      Submitted by {PERSONA_LABEL[c.sarSubmittedBy ?? ""] ?? c.sarSubmittedBy} on{" "}
                      {date(c.sarSubmittedAt)}. The BSA officer approves or returns it; whoever drafted or submitted it
                      cannot approve it.
                    </p>
                    <Button
                      variant="primary"
                      disabled={!officer}
                      onClick={() => openAction({ action: "fileSar", prefill: { case: c.caseId }, locked: ["case"] })}
                    >
                      Approve and file
                    </Button>
                    <Button
                      disabled={!officer}
                      onClick={() =>
                        openAction({ action: "returnSarForRework", prefill: { case: c.caseId }, locked: ["case"] })
                      }
                    >
                      Return for rework
                    </Button>
                  </>
                ) : null}
                {can("senior_investigator") || officer ? (
                  <Button
                    variant="ghost"
                    onClick={() => openAction({ action: "assignCase", prefill: { case: c.caseId }, locked: ["case"] })}
                  >
                    Reassign
                  </Button>
                ) : null}
                {!senior && !officer ? (
                  <p className="text-[13px] text-muted">
                    Signed in as {user?.display_name}, who can read this case but not act on it.
                  </p>
                ) : null}
              </div>
            </Section>
          ) : null}

          <Section title="Timeline">
            <Timeline caseId={c.caseId} />
          </Section>
        </div>
      </div>
    </>
  );
}
