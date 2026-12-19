// Capture README screenshots from a running stack (make up, then: pnpm screenshots).
// Uses the seeded demo world; run `make seed` first so no Action edits from earlier sessions show.
import { mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const WEB = process.env.WEB_URL ?? "http://localhost:3102";
const OUT = fileURLToPath(new URL("../../docs/images/", import.meta.url)); // decodes spaces in the path
const ENTITY = process.env.SCREENSHOT_ENTITY ?? "ENT-C0001248";

/** The case awaiting approval: its id depends on the seed run, so find it from the case list. */
async function pendingCase(page) {
  await page.goto(`${WEB}/cases`);
  const row = page.getByRole("table").first().getByRole("row").filter({ hasText: "Awaiting approval" }).first();
  await row.getByRole("link").first().click();
}

const shots = [
  { name: "alert-queue", path: "/", ready: (p) => p.getByText("Rules that fired") },
  {
    name: "case-workspace",
    open: pendingCase,
    ready: (p) => p.getByText("Every paragraph is supported by cited evidence"),
    act: async (p) => {
      await p
        .getByRole("button", { name: /^Cites E4/ })
        .first()
        .focus();
      await p.waitForTimeout(400);
    },
  },
  {
    name: "customer-network",
    path: `/entities/${ENTITY}`,
    ready: (p) => p.getByRole("heading", { name: "Money flows" }),
  },
  { name: "screening", path: "/screening", ready: (p) => p.getByRole("button", { name: "Resolve this hit" }) },
  { name: "record-matching", path: "/matching", ready: (p) => p.getByText("Name as entered") },
  { name: "models", path: "/model", ready: (p) => p.getByRole("img", { name: /Precision against recall/ }) },
  { name: "pipeline", path: "/pipeline", ready: (p) => p.getByText("Succeeded").first() },
];

await mkdir(OUT, { recursive: true });
const browser = await chromium.launch(process.env.CI ? {} : { channel: "chrome" });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
await context.addInitScript(() => localStorage.setItem("aml-investigations.persona", "investigator"));
const page = await context.newPage();
for (const shot of shots) {
  if (shot.open) await shot.open(page);
  else await page.goto(WEB + shot.path);
  await shot.ready(page).waitFor({ timeout: 20_000 });
  await page.waitForLoadState("networkidle");
  if (shot.act) await shot.act(page);
  await page.screenshot({ path: `${OUT}${shot.name}.png` });
  console.log("saved", shot.name);
}
await browser.close();
