import { test, expect } from "@playwright/test";
import { enterPos, trackErrors } from "../lib/pos.mjs";

// Pantallas del POS. Se navega por la barra lateral (SPA) en vez de recargar
// la aplicación: una sola entrada al POS y sin pedir NIP en cada pantalla.
const SCREENS = [
  { label: "Punto de venta", url: /\/pos\/ui\/2\/(product|floor)/ },
  { label: "Cuentas", url: /\/pos\/ui\/2\/ticket/ },
  { label: "Carta y precios", url: /\/pos\/ui\/2\/catalog/ },
  { label: "Inventario", url: /\/pos\/ui\/2\/inventory/ },
  { label: "Personal", url: /\/pos\/ui\/2\/employees/ },
  { label: "Configuración", url: /\/pos\/ui\/2\/admin/ },
];

test.describe("pantallas del POS", () => {
  test("cada pantalla carga sin errores de consola", async ({ page }) => {
    const errors = trackErrors(page);
    await enterPos(page);

    for (const screen of SCREENS) {
      await test.step(screen.label, async () => {
        await page.locator(".lr-nav-item").filter({ hasText: screen.label }).first().click();
        await expect(page).toHaveURL(screen.url);
        await expect(page.locator(".lr-sidebar")).toBeVisible();
      });
    }
    errors.assertNone();
  });
});
