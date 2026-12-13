import { test, expect } from "@playwright/test";
import { BASE, DB, trackErrors } from "../lib/pos.mjs";

// KDS: tablero de comandas de barra y cocina. Solo lectura (no cambia estados).
const STATIONS = [
  { key: "bar", title: "KDS Barra" },
  { key: "kitchen", title: "KDS Cocina" },
];

test.describe("KDS", () => {
  for (const station of STATIONS) {
    test(`tablero de ${station.title} carga sin errores`, async ({ page }) => {
      const errors = trackErrors(page);

      await page.goto(`${BASE}/web/login?db=${DB}`, { waitUntil: "domcontentloaded" });
      await page.fill("#login", process.env.QA_USER ?? "admin");
      await page.fill("#password", process.env.QA_PASSWORD ?? "admin");
      await page.click("button[type=submit]");
      await page.waitForURL(/\/odoo/, { timeout: 60_000 });

      await page.goto(`${BASE}/kds?station=${station.key}`, { waitUntil: "domcontentloaded" });
      await expect(page.locator(".brand h1")).toContainText(station.title);
      await expect(page.locator(".board")).toBeVisible();

      // Las tres columnas existen y cada una reporta su contador.
      for (const state of ["new", "preparing", "ready"]) {
        await expect(page.locator(`#col-${state}`)).toBeVisible();
        await expect(page.locator(`#n-${state}`)).toHaveText(/^\d+$/);
      }
      // El tablero terminó de cargar: o hay comandas o el estado vacío.
      await expect(page.locator("#list-new .empty, #list-new .card").first()).toBeVisible();

      errors.assertNone();
    });
  }
});
