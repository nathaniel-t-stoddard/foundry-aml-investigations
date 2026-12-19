# Design

A case-work tool for a bank's financial intelligence unit. Analysts work the alert queue,
investigators build cases and write Suspicious Activity Reports, and the BSA officer approves and
files them. The job is to get from an alert to a decision someone can defend: a dismissal with a
reason, or a SAR whose every sentence points at the evidence behind it.

The design borrows from the paper version of the job: a case file of numbered exhibits, a
narrative written against them, a highlighter to tie the two together, and a stamp when the report
is filed.

## Principles

- **Every claim points at evidence.** Narrative sentences cite exhibits (`[E3]`), resolved
  customer fields name the source record they came from, and alert reasons show the amounts behind them.
- **The queue says why it is ordered.** Each alert shows its model score, its rank compared with
  rules-only ordering, and the reasons the model gave, not only a score.
- **Decisions go through Actions.** Every change opens a form generated from the Ontology's Action
  metadata, with its submission checks (including four-eyes) shown live. Nothing writes directly.
- **Document type for documents, tool type for the tool.** Names, case titles and the SAR narrative
  are set in a serif, as they are in a case file. Tables, controls and figures use a sans.

## Color

| Token                  | Hex                   | Role                                                                |
| ---------------------- | --------------------- | ------------------------------------------------------------------- |
| `paper`                | `#eef1f5`             | App background (file-room grey)                                     |
| `sheet`                | `#ffffff`             | Working surfaces: tables, the case file, the narrative              |
| `ink` / `ink-2`        | `#141b2d` / `#313b52` | Text (blue-black, like a ballpoint), primary buttons                |
| `muted`                | `#576075`             | Secondary text (5.5:1 on `paper`, 6.3:1 on `sheet`)                 |
| `rule` / `rule-soft`   | `#d2d8e2` / `#e4e8ef` | Borders and table rules                                             |
| `marker`               | `#ffe36e`             | Highlighter: links a citation to its exhibit. Used for nothing else |
| `risk` / `risk-wash`   | `#a8231b` / `#fbeae8` | High priority, confirmed watchlist match, overdue, invalid          |
| `watch` / `watch-wash` | `#8a5300` / `#faf0dc` | Medium priority, needs review, due soon                             |
| `clear` / `clear-wash` | `#17675a` / `#e1f0eb` | Cleared, false positive, on track, valid                            |
| `focus`                | `#2457c5`             | Keyboard focus ring                                                 |

Status is never shown by color alone: every tag carries its word, and score bars carry the number.

## Type

- **Public Sans** (the U.S. Web Design System face) for the interface, tables and figures, with
  tabular numerals wherever numbers line up.
- **Source Serif 4** for page titles, customer and case names, exhibit summaries and the narrative.
- Scale on a 15 px base: 12.5, 13.5, 15, 18, 23, 30. No all-caps labels, no monospace.

## Layout

```
+-------------------------------------------------------------------------------+
| AML Investigations  Alert queue  Cases  Screening  Record matching ...  date  persona |
+-------------------------------------------------------------------------------+
| Page title (serif)                                        primary action      |
| One sentence with the numbers that matter                                     |
| +-- ranked list --------------------+ +-- selected item -------------------+ |
| |                                   | | why it is here, evidence, actions   | |
| +-----------------------------------+ +------------------------------------+ |
+-------------------------------------------------------------------------------+

Case workspace (xl):
| Exhibits E1..En | Narrative (edit / read with citations) | Deadline, checks, timeline |
```

- List-and-detail for the queues (alerts, screening hits, record matches), so a reviewer works
  down a list without losing their place.
- The case workspace keeps exhibits and narrative side by side. Pointing at a citation highlights
  its exhibits; pointing at an exhibit highlights every sentence that cites it.
- Columns stack below `lg`; tables scroll sideways rather than wrapping identifiers.

## The one bold element

The citation tag. In the narrative, `[E3, E5]` becomes small exhibit tags; hovering or focusing one
paints its exhibits with the highlighter, and amounts the validator could not ground in cited
evidence are underlined in `risk`. Everything else stays quiet: no shadows, no gradients, borders
and spacing separate surfaces.

## Accessibility

- Visible focus everywhere; dialogs, menus and tabs use Radix primitives.
- Citation linking works from the keyboard (focus a tag) as well as the pointer.
- The network graph and charts have text equivalents (tables or summaries) beside them.
- The only motion is the highlighter fading in, removed under `prefers-reduced-motion`.
