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
    // El botón se busca por clase: su texto es «Reembolso», igual que el de
    // las filas de Cuentas de reembolsos ya cobrados («POS/88 (Reembolso)»),
    // y un selector por nombre acaba pulsando la fila en vez del botón.
    await page.locator(".orderline").first().click();
    await page.waitForTimeout(1_500);
    await page.locator(".pay-order-button").first().click();
    await page.waitForTimeout(7_000);
    await shot(page, testInfo, "02-orden-negativa");

    // 5. El reembolso abre el cobro en la pantalla de pago con total negativo.
    await expect(page.locator(".payment-screen")).toBeVisible();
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

  // El cajero puede pulsar «Reembolso» sin marcar antes la línea: al abrir la
  // cuenta el core selecciona la primera línea reembolsable. Se vigila que ese
  // camino no dependa de un clic previo (si faltara la selección,
  // _prepareAutoRefundOnOrder devuelve false y onDoRefund sale en silencio).
  test("reembolsa una cuenta de una línea sin seleccionarla antes", async ({ page }, testInfo) => {
    const errors = trackErrors(page);
    await enterPos(page);

    await openFreeTable(page);
    const cartText = await page.locator(".lr-salon-cart").innerText();
    const tableNo = Number(/Mesa (\d+)/.exec(cartText)?.[1] ?? 1);
    await addToCart(page, "Caguama", 1);
    await loadOpenOrder(page, tableNo);
    await page.getByRole("button", { name: /Cobrar/ }).first().click();
    await page.waitForTimeout(8_000);
    await page.getByText("Efectivo", { exact: true }).first().click();
    await page.waitForTimeout(2_000);
    await page.getByRole("button", { name: /^Validar$/ }).first().click();
    await page.waitForTimeout(7_000);
    await expect(page.getByText("Importe pagado")).toBeVisible();

    await gotoPosRoute(page, "/ticket");
    await page.locator(".pos-search-bar .filter").click();
    await page.locator(".pos-search-bar .options .dropdown-item").filter({ hasText: "Pagado" }).click();
    await page.waitForTimeout(4_000);
    const row = page
      .locator(".order-row")
      .filter({ hasText: `T ${tableNo} - POS/` })
      .first();
    await expect(row).toBeVisible();
    await row.click();
    await page.waitForTimeout(3_000);

    // Sin tocar la línea: la cuenta tiene una sola y debe reembolsarse igual.
    await page.locator(".pay-order-button").first().click();
    await page.waitForTimeout(7_000);
    await shot(page, testInfo, "01-sin-seleccion");

    await expect(page.locator(".payment-screen")).toBeVisible();
    await expect(page.getByText(/-70\.00/).first()).toBeVisible();
    errors.assertNone();
  });
});
