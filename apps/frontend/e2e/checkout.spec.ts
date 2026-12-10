import { expect, test, type Page } from "@playwright/test";

/**
 * Sprint 4 gate: a takeaway order goes to the kitchen (KOT), is billed, paid half in
 * cash (with change) and half by UPI, and the bill prints.
 *
 * Runs against a live dev stack with the Desi Rasoi seed (owner@desirasoi.test, item MD, no modifiers).
 * It leaves one paid takeaway order behind, and the owner's cash drawer open if it had
 * to open one.
 */
const EMAIL = process.env.E2E_EMAIL ?? "owner@desirasoi.test";
const PASSWORD = process.env.E2E_PASSWORD ?? process.env.SMOKE_PASSWORD ?? "";

const money = (text: string) => Number(text.replace(/[^\d.]/g, ""));

async function signIn(page: Page) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((url) => !url.pathname.startsWith("/login"));
}

test.beforeEach(async ({ page }) => {
  test.skip(!PASSWORD, "Set E2E_PASSWORD (the seeded owner's password).");
  // Count print calls instead of opening the print dialog.
  await page.addInitScript(() => {
    const w = window as unknown as { __prints: number; print: () => void };
    w.__prints = 0;
    w.print = () => {
      w.__prints += 1;
    };
  });
});

test("order -> KOT -> bill -> split pay -> print", async ({ page }) => {
  await signIn(page);

  // 1. Order in the POS, sent to the kitchen.
  await page.goto("/pos");
  await page.getByRole("group", { name: "Order type" }).getByRole("button", { name: "Takeaway" }).click();
  const find = page.getByRole("searchbox", { name: "Find an item by name or short code" });
  await find.fill("MD");
  await page.getByRole("button", { name: /Masala Dosa/ }).first().click();
  await expect(page.getByRole("complementary", { name: "Current order" })).toContainText("Masala Dosa");
  await page.getByRole("button", { name: "Send to kitchen" }).click();
  const sent = page.getByText(/Order #\d+ sent to the kitchen/);
  await expect(sent).toBeVisible();
  const orderNo = /#(\d+)/.exec((await sent.textContent()) ?? "")![1]!;

  // 2. The order's KOT, from the Orders screen.
  await page.goto("/orders");
  await page.getByRole("button", { name: new RegExp(`^#${orderNo}\\b`) }).click();
  const orderPanel = page.getByRole("dialog", { name: "Order" });
  await expect(orderPanel.getByRole("heading", { name: "KOTs" })).toBeVisible();
  await expect(orderPanel.getByText(/KOT \d+ · /).first()).toBeVisible();

  // 3. Bill it.
  await orderPanel.getByRole("button", { name: "Bill", exact: true }).click();
  const billPanel = page.getByRole("dialog", { name: `Bill for order #${orderNo}` });
  const generate = billPanel.getByRole("button", { name: /^Generate bill · ₹/ });
  await expect(generate).toBeEnabled();
  await generate.click();
  await expect(billPanel.getByText(/^Bill .+ issued: ₹/)).toBeVisible();
  const invoiceNo = /Bill (\S+) issued/.exec((await billPanel.getByText(/^Bill .+ issued: ₹/).textContent()) ?? "")![1]!;

  // 4. Split: ₹100 cash from a ₹500 note, the rest by UPI.
  const take = billPanel.getByRole("button", { name: /^Take ₹/ });
  const due = money((await take.textContent()) ?? "");
  expect(due).toBeGreaterThan(100);
  await billPanel.getByLabel("Amount").fill("100");
  await billPanel.getByLabel("Cash handed over").fill("500");
  await expect(billPanel.getByTestId("change-preview")).toHaveText("Change ₹400.00");
  await billPanel.getByRole("button", { name: "Split: add a payment" }).click();
  await billPanel.getByRole("radiogroup", { name: "Method 2" }).getByRole("radio", { name: "UPI" }).click();
  await expect(billPanel.getByLabel("Amount").nth(1)).toHaveValue((due - 100).toFixed(2));
  await billPanel.getByLabel("Reference (optional)").fill("E2E-UTR");
  await take.click();

  // No open drawer yet: open one with an empty float and take the payment in one go.
  const paid = billPanel.getByText(`Bill ${invoiceNo} is paid.`);
  const openDrawer = billPanel.getByLabel("Cash in the drawer now");
  await expect(paid.or(openDrawer)).toBeVisible();
  if (await openDrawer.isVisible()) {
    await openDrawer.fill("0");
    await billPanel.getByRole("button", { name: /^Open drawer and take/ }).click();
  }
  await expect(paid).toBeVisible();
  await expect(billPanel.getByTestId("change")).toHaveText("Give back ₹400.00");

  // 5. Print: the slip shows both payments and window.print() runs once.
  await billPanel.getByRole("button", { name: "Print bill" }).click();
  const slip = page.getByTestId("bill-slip");
  await expect(slip).toContainText(invoiceNo);
  await expect(slip).toContainText("Paid by Cash");
  await expect(slip).toContainText("Paid by UPI");
  await expect(slip).toContainText("Masala Dosa");
  expect(await page.evaluate(() => (window as unknown as { __prints: number }).__prints)).toBe(1);
});
