import { test, expect } from "@playwright/test";
import {
  ALLOW_WRITES,
  addToCart,
  enterPos,
  gotoPosRoute,
  loadOpenOrder,
  openFreeTable,
  shot,
  trackErrors,
} from "../lib/pos.mjs";

// Reembolso: cobrar una unidad en efectivo y devolverla desde Cuentas.
// Escribe en la base objetivo (venta + orden negativa): exige QA_ALLOW_WRITES=1.
test.describe("reembolso", () => {
  test.skip(!ALLOW_WRITES, "Escrituras desactivadas: exporta QA_ALLOW_WRITES=1 (solo staging)");

  test("devuelve una venta pagada en efectivo", async ({ page }, testInfo) => {
    const errors = trackErrors(page);
    await enterPos(page);

    // 1. Venta de 1 Caguama = $70.00 en una mesa libre.
    await openFreeTable(page);
    const cartText = await page.locator(".lr-salon-cart").innerText();
    const tableNo = Number(/Mesa (\d+)/.exec(cartText)?.[1] ?? 1);
    await addToCart(page, "Caguama", 1);
    await expect(page.locator(".lr-salon-cart-total")).toContainText("70.00");

    // 2. Cobro exacto: el método completa el saldo pendiente.
    await loadOpenOrder(page, tableNo);
    await page.getByRole("button", { name: /Cobrar/ }).first().click();
    await page.waitForTimeout(8_000);
    await page.getByText("Efectivo", { exact: true }).first().click();
    await page.waitForTimeout(2_000);
    await page.getByRole("button", { name: /^Validar$/ }).first().click();
    await page.waitForTimeout(7_000);
    await expect(page.getByText("Importe pagado")).toBeVisible();
    await shot(page, testInfo, "01-venta-cobrada");

    // 3. Cuentas: la orden recién pagada queda arriba ($70.00, Pagado).
    await gotoPosRoute(page, "/ticket");
    const row = page
      .locator(".order-row")
      .filter({ hasText: `T ${tableNo} - POS/` })
      .filter({ hasText: "70.00" })
      .first();
    await expect(row).toBeVisible();
    await expect(row).toContainText("Pagado");
    await row.click();
    await page.waitForTimeout(3_000);

    // 4. Seleccionar la línea y pedir el reembolso (un solo ítem: completo).
    await page.locator(".orderline").first().click();
    await page.waitForTimeout(1_500);
    await page.getByRole("button", { name: /Reembolso/ }).first().click();
    await page.waitForTimeout(7_000);
    await shot(page, testInfo, "02-orden-negativa");

    // 5. La orden de reembolso llega al cobro con total negativo.
    await expect(page.getByText(/-70\.00/).first()).toBeVisible();
    await page.getByRole("button", { name: /Cobrar/ }).first().click();
    await page.waitForTimeout(8_000);
    await expect(page.getByText(/-70\.00/).first()).toBeVisible();
    await page.getByText("Efectivo", { exact: true }).first().click();
    await page.waitForTimeout(2_000);
    await shot(page, testInfo, "03-reembolso-efectivo");

    await page.getByRole("button", { name: /^Validar$/ }).first().click();
    await page.waitForTimeout(7_000);
    await expect(page.getByText("Importe pagado")).toBeVisible();
    await expect(page.getByText(/-70\.00/).first()).toBeVisible();
    await shot(page, testInfo, "04-reembolso-validado");

    errors.assertNone();
  });
});
