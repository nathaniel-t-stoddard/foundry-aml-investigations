import { expect, type Page, test } from "@playwright/test";

// Read-only walk through the main flows against a running, seeded stack. Actions are opened and
// checked, never applied, and drafting a narrative saves nothing, so the suite can run repeatedly
// against the same data.

async function persona(page: Page, label: string) {
  await page.getByLabel("Demo persona").selectOption({ label });
}

async function openCase(page: Page, status: "Open" | "Awaiting approval") {
  await page.goto("/cases");
  const row = page.getByRole("table").first().getByRole("row").filter({ hasText: status }).first();
  await row.getByRole("link").first().click();
  await expect(page.getByRole("heading", { name: "SAR narrative" })).toBeVisible();
}

test("alert queue ranks by model score and explains the top alert", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Ranked alerts" })).toBeVisible();
  await expect(page.getByText(/ordering by rules alone took \d+/)).toBeVisible();
  await expect(page.getByText(/^#1 of \d+/)).toBeVisible();
  await expect(page.getByText("Rules that fired")).toBeVisible();
  await page.getByRole("button", { name: "Escalate to a case" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Submission checks")).toBeVisible();
  await expect(dialog.getByText("The alert is still open: checked once the fields above are filled in")).toBeVisible();
  await dialog.getByLabel(/^Note/).fill("Funds moved on within days to a high-risk jurisdiction.");
  await expect(dialog.getByText("The alert is still open", { exact: true })).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Escalate alert to a case" })).toBeEnabled();
  await dialog.getByRole("button", { name: "Cancel" }).click();
});

test("drafting from exhibits passes validation, and an invented amount fails it", async ({ page }) => {
  await page.goto("/");
  await persona(page, "Jordan Reyes, senior investigator");
  await openCase(page, "Open");
  await page.getByRole("button", { name: /Draft from exhibits|Redraft from exhibits/ }).click();
  await expect(page.getByText("Every paragraph is supported by cited evidence")).toBeVisible();
  await page.getByRole("tab", { name: "Edit" }).click();
  const editor = page.getByLabel("SAR narrative");
  await editor.fill(`${await editor.inputValue()}\n\nThe customer also received $987,654.00 in cash [E1].`);
  await expect(page.getByText(/\d+ problems? to fix before submitting/)).toBeVisible();
  await expect(page.getByText(/\$987,654\.00/).last()).toBeVisible();
});

test("citation tags point at their exhibits", async ({ page }) => {
  await openCase(page, "Awaiting approval");
  const tag = page.getByRole("button", { name: /^Cites E2/ }).first();
  await tag.focus();
  await expect(page.getByRole("list", { name: "Exhibits" }).locator("li.marked").first()).toBeVisible();
});

test("only the BSA officer can approve, under the four-eyes rule", async ({ page }) => {
  await page.goto("/");
  await persona(page, "Jordan Reyes, senior investigator");
  await openCase(page, "Awaiting approval");
  await expect(page.getByRole("button", { name: "Approve and file" })).toBeDisabled();
  await persona(page, "Morgan Patel, BSA officer");
  await page.getByRole("button", { name: "Approve and file" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("You did not draft or submit this SAR (four-eyes rule)")).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await persona(page, "Jordan Reyes, senior investigator");
});

test("customer view shows the money-flow network and where the profile came from", async ({ page }) => {
  await page.goto("/entities");
  await page.getByLabel("Search customers by name").fill("Kim");
  await page.getByRole("link", { name: /Kim/ }).first().click();
  await expect(page.getByRole("img", { name: /parties and \d+ money flows/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Money flows" })).toBeVisible();
});

test("screening and record matching put both sides next to each other", async ({ page }) => {
  await page.goto("/screening");
  await expect(page.getByText(/\d+ of \d+ name hits were cleared automatically/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Resolve this hit" })).toBeVisible();
  await page.goto("/matching");
  await expect(page.getByText("between 20% and 95% likely")).toBeVisible();
  await expect(page.getByText("Name as entered")).toBeVisible();
});

test("models page shows the backtest and the matcher's weights", async ({ page }) => {
  await page.goto("/model");
  await expect(page.getByRole("img", { name: /Precision against recall/ })).toBeVisible();
  await expect(page.getByText(/fewer false positives worked/)).toBeVisible();
  await page.getByRole("button", { name: "Businesses" }).click();
  await expect(page.getByText("Tax ID (EIN)")).toBeVisible();
});

test("pipeline shows the latest build and lineage", async ({ page }) => {
  await page.goto("/pipeline");
  await expect(page.getByText("Succeeded").first()).toBeVisible();
  await expect(page.getByRole("img", { name: "Dataset lineage" })).toBeVisible();
});
