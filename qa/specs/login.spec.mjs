import { test, expect } from "@playwright/test";
import { loginWeb, trackErrors, DB } from "../lib/pos.mjs";

test("login del backend sobre la base objetivo", async ({ page }) => {
  const errors = trackErrors(page);
  await loginWeb(page);
  await expect(page.locator(".o_user_menu")).toContainText(/admin/i);
  // El backend no debe arrastrar errores propios en el arranque.
  expect(errors.errors, `db=${DB}`).toEqual([]);
});
