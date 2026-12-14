import { test, expect } from "@playwright/test";
import {
  ALLOW_WRITES,
  addToCart,
  deleteDraftOrdersSince,
  enterPos,
  lastOrderId,
  loadOpenOrder,
  openFreeTable,
  shot,
  trackErrors,
} from "../lib/pos.mjs";

// División de cuenta: mesa con 2 unidades → una cuenta hija con 1 unidad.
// Escribe en la base objetivo (crea la cuenta hija): exige QA_ALLOW_WRITES=1.
test.describe("dividir cuenta", () => {
  test.skip(!ALLOW_WRITES, "Escrituras desactivadas: exporta QA_ALLOW_WRITES=1 (solo staging)");

  test("mueve una unidad a una cuenta hija sin perder el total", async ({ page }, testInfo) => {
    const errors = trackErrors(page);
    await enterPos(page);

    // La división deja dos cuentas en borrador que ocupan la mesa: se anota la
    // marca de agua para borrarlas al terminar, haya pasado o no el test.
    const baseline = await lastOrderId(page);

    try {
      // 2 Caguamas = $140.00 (IVA incluido) en una mesa libre.
      await openFreeTable(page);
      const cartText = await page.locator(".lr-salon-cart").innerText();
      const tableNo = Number(/Mesa (\d+)/.exec(cartText)?.[1] ?? 1);
      await addToCart(page, "Caguama", 2);
      await expect(page.locator(".lr-salon-cart-total")).toContainText("140.00");

      // La cabecera con «Dividir» vive en la pantalla de la cuenta.
      await loadOpenOrder(page, tableNo);
      const split = page.locator(".lr-orderhead-split");
      await expect(split).toBeVisible();
      await split.click();
      await expect(page.locator(".lr-split-screen")).toBeVisible();
      await expect(page.getByRole("heading", { name: "Dividir cuenta" })).toBeVisible();

      // Mover 1 de las 2 unidades a una cuenta hija con etiqueta.
      const firstRow = page.locator(".lr-split-lines tbody tr").first();
      await firstRow.locator("input").fill("1");
      await page.locator(".lr-split-side label input").fill("QA hija");
      await shot(page, testInfo, "01-dividir");

      await page.getByRole("button", { name: "Crear cuenta hija" }).click();

      // La mesa ya tiene cuenta: el POS confirma la segunda antes de dividir.
      const confirmSecond = page.getByRole("button", { name: "Crear otra cuenta" });
      try {
        await confirmSecond.waitFor({ timeout: 8_000 });
        await confirmSecond.click();
      } catch {
        // Sin diálogo: la división se aplicó directo.
      }

      // El POS recarga del servidor: la mesa queda con dos cuentas de $70.00.
      const checks = page.locator(".lr-split-checks article");
      await expect(checks).toHaveCount(2, { timeout: 40_000 });
      await expect(checks.filter({ hasText: "QA hija" })).toHaveCount(1);
      await expect(checks.filter({ hasText: "QA hija" })).toContainText("70.00");

      const totals = await checks.allInnerTexts();
      const sum = totals.reduce((acc, text) => {
        const match = /(\d[\d,]*\.\d{2})/.exec(text);
        return acc + (match ? Number(match[1].replace(/,/g, "")) : 0);
      }, 0);
      expect(sum).toBeCloseTo(140, 2);
      await shot(page, testInfo, "02-cuentas-divididas");

      errors.assertNone();
    } finally {
      // Sin esto la mesa queda ocupada con dos borradores por cada corrida.
      const removed = await deleteDraftOrdersSince(page, baseline);
      console.log(`borradores de la división eliminados: ${removed.join(", ") || "ninguno"}`);
    }
  });
});
