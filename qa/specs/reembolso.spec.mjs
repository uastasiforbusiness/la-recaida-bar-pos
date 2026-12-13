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

  // FIXME: con la cuenta pagada seleccionada y su línea marcada (toRefund = 1),
  // pulsar «Reembolso» deja al usuario en Cuentas y no crea la orden negativa:
  // onDoRefund sale antes de pos.setOrder/navigate. Reproducido el 2026-12-12 en
  // odoo_pos_staging con el cajero Administrator (lr_can_refund = true).
  test.fixme("devuelve una venta pagada en efectivo", async ({ page }, testInfo) => {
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

    // 3. Cuentas: el filtro «Activo» oculta las pagadas; se cambia a «Pagado».
    await gotoPosRoute(page, "/ticket");
    await page.locator(".pos-search-bar .filter").click();
    await page.locator(".pos-search-bar .options .dropdown-item").filter({ hasText: "Pagado" }).click();
    await page.waitForTimeout(4_000);

    // La venta recién cobrada es la primera cuenta pagada de esa mesa.
    const row = page
      .locator(".order-row")
      .filter({ hasText: `T ${tableNo} - POS/` })
      .first();
    await expect(row).toBeVisible();
    await expect(row).toContainText("Pagado");
    await expect(row).not.toContainText("Reembolso");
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
