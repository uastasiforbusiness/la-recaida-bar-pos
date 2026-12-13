import { test, expect } from "@playwright/test";
import { enterPos, shot, trackErrors } from "../lib/pos.mjs";

// Inventario del POS: existencias, mínimo y agotados. Solo lectura: no se
// registran mermas, conteos ni cambios de 86.
test.describe("inventario", () => {
  test("stock y filtros cargan sin errores", async ({ page }, testInfo) => {
    const errors = trackErrors(page);
    await enterPos(page);

    await page.locator(".lr-nav-item").filter({ hasText: "Inventario" }).first().click();
    await expect(page).toHaveURL(/\/pos\/ui\/2\/inventory/);
    await expect(page.locator(".lr-inv-screen")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Inventario" })).toBeVisible();
    await expect(page.getByLabel("Buscar producto")).toBeVisible();
    await expect(page.locator(".lr-inv-error")).toHaveCount(0);

    // Filtros de operación: bajo stock y 86 disponibles y conmutables.
    await page.getByRole("button", { name: "Bajo stock", exact: true }).click();
    await expect(page.getByRole("button", { name: "Bajo stock", exact: true })).toHaveClass(
      /lr-active/
    );
    await expect(page.locator(".lr-inv-message").filter({ hasText: "Cargando" })).toHaveCount(0);
    await shot(page, testInfo, "inventario");

    errors.assertNone();
  });
});
