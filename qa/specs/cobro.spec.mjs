import { test, expect } from "@playwright/test";
import {
  ALLOW_WRITES,
  addTipPercent,
  addToCart,
  enterPos,
  loadOpenOrder,
  openFreeTable,
  sendComanda,
  shot,
  trackErrors,
} from "../lib/pos.mjs";

// Flujo de cobro completo: mesa → comanda → propina → cobro en efectivo.
// Escribe en la base objetivo (crea pedido, propina y pago): exige
// QA_ALLOW_WRITES=1 y NUNCA debe correr contra producción.
test.describe("flujo de cobro", () => {
  test.skip(!ALLOW_WRITES, "Escrituras desactivadas: exporta QA_ALLOW_WRITES=1 (solo staging)");

  test("mesa, comanda, propina 15% y cambio en efectivo", async ({ page }, testInfo) => {
    const errors = trackErrors(page);
    await enterPos(page);
    await shot(page, testInfo, "01-pos");

    // 1. Mesa libre + 2 Caguamas = $140.00 (IVA incluido)
    await openFreeTable(page);
    const cartText = await page.locator(".lr-salon-cart").innerText();
    const tableNo = Number(/Mesa (\d+)/.exec(cartText)?.[1] ?? 1);
    await addToCart(page, "Caguama", 2);
    await expect(page.locator(".lr-salon-cart-total")).toContainText("140.00");
    await shot(page, testInfo, "02-carrito");

    // 2. Comanda: solo el delta de líneas nuevas
    await expect(page.locator(".lr-salon-cart-send")).toContainText("Enviar comanda");
    await sendComanda(page);
    await expect(page.locator(".lr-table-status").first()).toBeVisible();
    await shot(page, testInfo, "03-comanda-enviada");

    // 3. Cuenta → cobro
    await loadOpenOrder(page, tableNo);
    await page.getByRole("button", { name: /Cobrar/ }).first().click();
    await page.waitForTimeout(8_000);
    await expect(page.getByText("Efectivo", { exact: true }).first()).toBeVisible();
    await expect(page.getByText("Tarjeta", { exact: true }).first()).toBeVisible();

    // 4. Propina 15% sobre $140 = $21.00 → total $161.00
    await expect(page.getByRole("button", { name: /Propina/ }).first()).toBeVisible();
    await addTipPercent(page, 15);
    await expect(page.getByText("161.00").first()).toBeVisible();
    await shot(page, testInfo, "04-propina");

    // 5. Pago con $200 sobre $161 → cambio $39.00, siempre en positivo
    for (const digit of ["2", "0", "0"]) {
      await page.getByRole("button", { name: digit, exact: true }).first().click();
      await page.waitForTimeout(300);
    }
    await expect(page.getByText("Cambio", { exact: false }).first()).toBeVisible();
    await expect(page.getByText("$-39.00")).toHaveCount(0);
    await expect(page.getByText("39.00").first()).toBeVisible();
    await shot(page, testInfo, "05-pago-efectivo");

    // 6. Validar: confirmación con efectivo recibido y cambio devuelto
    await page.getByRole("button", { name: /^Validar$/ }).first().click();
    await page.waitForTimeout(7_000);
    await expect(page.getByText("Importe pagado")).toBeVisible();
    await expect(page.getByText("161.00").first()).toBeVisible();
    await expect(page.getByText("Efectivo recibido")).toBeVisible();
    await expect(page.getByText("200.00").first()).toBeVisible();
    await expect(page.getByText("Cambio", { exact: true })).toBeVisible();
    await expect(page.getByText("39.00").first()).toBeVisible();
    await shot(page, testInfo, "06-confirmacion");

    errors.assertNone();
  });
});
