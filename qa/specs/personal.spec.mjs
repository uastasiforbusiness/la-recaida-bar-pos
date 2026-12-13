import { test, expect } from "@playwright/test";
import { enterPos, shot, trackErrors } from "../lib/pos.mjs";

// Personal: empleados, turnos, ventas y propinas del día. Solo lectura: la
// edición de roles y capacidades se prueba en los tests de Odoo.
test.describe("personal", () => {
  test("lista de empleados y filtros cargan sin errores", async ({ page }, testInfo) => {
    const errors = trackErrors(page);
    await enterPos(page);

    await page.locator(".lr-nav-item").filter({ hasText: "Personal" }).first().click();
    await expect(page).toHaveURL(/\/pos\/ui\/2\/employees/);
    await expect(page.locator(".lr-emp-screen")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Personal" })).toBeVisible();
    await expect(page.getByLabel("Buscar empleado")).toBeVisible();
    await expect(page.locator(".lr-emp-error")).toHaveCount(0);

    // Cuatro indicadores (empleados, en turno, ventas y propinas de hoy).
    await expect(page.locator(".lr-emp-stats article")).toHaveCount(4);
    // Hay empleados activos listados o el mensaje de lista vacía.
    await expect(
      page.locator(".lr-emp-grid .lr-emp-card, .lr-emp-message").first()
    ).toBeVisible();
    await shot(page, testInfo, "personal");

    errors.assertNone();
  });
});
