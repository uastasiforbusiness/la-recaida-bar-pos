// Helpers compartidos por las specs del POS.
// Solo lectura salvo que una spec cree pedidos de forma explícita.

import { mkdirSync } from "node:fs";
import { dirname } from "node:path";

export const BASE = process.env.QA_BASE ?? "http://127.0.0.1:8070";
export const DB = process.env.QA_DB ?? "odoo_pos_staging";
export const CONFIG_ID = process.env.QA_CONFIG ?? "2";
export const USER = process.env.QA_USER ?? "admin";
export const PASSWORD = process.env.QA_PASSWORD ?? "admin";
export const PIN = process.env.QA_PIN ?? "1111";
export const CASHIER = process.env.QA_CASHIER ?? "Administrator";

// Las specs que escriben (pedidos, cobros) exigen esta bandera.
export const ALLOW_WRITES = process.env.QA_ALLOW_WRITES === "1";

export const pos = (route = "") => `${BASE}/pos/ui/${CONFIG_ID}${route}`;

/** Recolecta errores de consola y excepciones de página. */
export function trackErrors(page) {
  const errors = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") errors.push(msg.text().slice(0, 300));
  });
  page.on("pageerror", (err) => errors.push(`pageerror: ${err.message.slice(0, 300)}`));
  return {
    errors,
    assertNone() {
      if (errors.length) throw new Error(`Errores de consola:\n${errors.join("\n")}`);
    },
  };
}

/** Login del backend web (necesario para el POS con pos_hr). */
export async function loginWeb(page) {
  await page.goto(`${BASE}/web/login?db=${DB}`, { waitUntil: "domcontentloaded" });
  await page.fill("#login", USER);
  await page.fill("#password", PASSWORD);
  await page.click("button[type=submit]");
  await page.waitForURL(/\/odoo/, { timeout: 60_000 });
}

/**
 * Sesión en control de apertura: el POS pide el efectivo inicial antes de
 * operar y bloquea toda la interfaz. Abrir la caja es una escritura, así que
 * en modo solo lectura se aborta con un mensaje claro.
 */
async function openSessionIfNeeded(page) {
  if (!(await page.getByText("Control de apertura").count())) {
    return false;
  }
  if (!ALLOW_WRITES) {
    throw new Error(
      "La sesión del POS está en control de apertura. Ábrela desde el POS o corre con QA_ALLOW_WRITES=1."
    );
  }
  await page.getByRole("button", { name: /Abrir caja registradora/ }).click();
  await page.waitForTimeout(6_000);
  return true;
}

/**
 * Deja el POS operable: login web, NIP del empleado, apertura de caja y
 * selección de cajero, en el orden en que la app los pida.
 */
async function ensurePosReady(page) {
  if (/\/web\/login/.test(page.url())) {
    await loginWeb(page);
    await page.goto(pos(), { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(4_000);
  }
  const sidebar = page.locator(".lr-sidebar").first();
  // El NIP sigue en el DOM tras entrar; solo cuenta si está a la vista.
  const pin = page.getByPlaceholder("Ingresa tu NIP").filter({ visible: true });
  // El diálogo de cajero se superpone al NIP: se atiende antes que el campo.
  const cashier = page.getByRole("button", { name: new RegExp(CASHIER) }).filter({ visible: true });
  // La apertura de caja aparece cuando el salón ya montó: no basta ver la
  // barra lateral, hacen falta dos comprobaciones limpias seguidas.
  let clean = 0;
  for (let attempt = 0; attempt < 14; attempt++) {
    if (await openSessionIfNeeded(page)) {
      clean = 0;
    } else if (/\/web\/login/.test(page.url())) {
      await loginWeb(page);
      await page.goto(pos(), { waitUntil: "domcontentloaded" });
      await page.waitForTimeout(4_000);
    } else if (await cashier.count()) {
      await cashier.first().click();
      await page.waitForTimeout(6_000);
      clean = 0;
    } else if (await pin.count()) {
      await pin.fill(PIN);
      await page.keyboard.press("Enter");
      await page.waitForTimeout(4_000);
      clean = 0;
    } else if (await sidebar.isVisible().catch(() => false)) {
      clean += 1;
      if (clean >= 2) {
        return;
      }
      await page.waitForTimeout(1_500);
    } else {
      clean = 0;
      await page.waitForTimeout(2_000);
    }
  }
  await sidebar.waitFor({ timeout: 30_000 });
}

/** Entra al POS: sesión web si hace falta, PIN del empleado y selección de cajero. */
export async function enterPos(page) {
  await page.goto(pos(), { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(5_000);
  await ensurePosReady(page);
}

/** Navega a una ruta del POS recargando la app; vuelve a entrar si pide NIP. */
export async function gotoPosRoute(page, route) {
  await page.goto(pos(route), { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(5_000);
  await ensurePosReady(page);
  await page.waitForTimeout(3_000);
}

/** Abre la primera mesa libre del salón. Crea un pedido: solo con ALLOW_WRITES. */
export async function openFreeTable(page) {
  await gotoPosRoute(page, "/floor");
  await page.waitForTimeout(4_000);
  const free = page.locator(".floor-table").filter({ hasText: "Disponible" }).first();
  await free.click();
  await page.waitForTimeout(7_000);
}

/** Agrega un producto de la carta al carrito del salón. */
export async function addToCart(page, productName, times = 1) {
  const item = page
    .locator(".lr-salon-cart-product")
    .filter({ hasText: productName })
    .first();
  for (let i = 0; i < times; i++) {
    await item.click();
    await page.waitForTimeout(900);
  }
}

/** Envía la comanda (delta de líneas nuevas) a barra/cocina. */
export async function sendComanda(page) {
  const send = page.locator(".lr-salon-cart-send");
  await send.click();
  await page.waitForTimeout(7_000);
}

/** Captura una pantalla y la adjunta al reporte HTML de la corrida. */
export async function shot(page, testInfo, name) {
  const file = testInfo.outputPath(`${name}.png`);
  mkdirSync(dirname(file), { recursive: true });
  await page.screenshot({ path: file });
  await testInfo.attach(name, { path: file, contentType: "image/png" });
}

/**
 * Agrega propina en la pantalla de cobro con el diálogo nativo: elige el
 * tipo porcentaje, teclea el valor y confirma. Requiere `iface_tipproduct`
 * y `tip_product_id` en la config, y una sesión abierta con esa config.
 */
export async function addTipPercent(page, percent) {
  await page.getByRole("button", { name: /Propina/ }).first().click();
  // El teclado del cobro sigue montado detrás del modal: se teclea dentro
  // del diálogo o el clic lo intercepta el overlay.
  const dialog = page.getByRole("dialog").filter({ hasText: /propina/i });
  await dialog.locator(".number-popup-type-percent").click();
  for (const digit of String(percent)) {
    await dialog.getByRole("button", { name: digit, exact: true }).first().click();
    await page.waitForTimeout(200);
  }
  await dialog.getByRole("button", { name: /^(Confirmar|Confirm)$/ }).click();
  await page.waitForTimeout(3_000);
}

/**
 * Llama al ORM por JSON-RPC con la sesión web de la página. Es la vía que usa
 * el backend para escribir: no toca la base por fuera de Odoo.
 */
async function callKw(page, model, method, args, kwargs = {}) {
  const res = await page.request.post(`${BASE}/web/dataset/call_kw`, {
    data: {
      jsonrpc: "2.0",
      method: "call",
      params: { model, method, args, kwargs },
    },
  });
  const body = await res.json();
  if (body.error) {
    const detail = body.error.data?.message ?? body.error.message;
    throw new Error(`${model}.${method}: ${detail}`);
  }
  return body.result;
}

/** Id del pedido más reciente: marca de agua para saber qué crea una corrida. */
export async function lastOrderId(page) {
  const ids = await callKw(page, "pos.order", "search", [[["id", ">", 0]]], {
    limit: 1,
    order: "id desc",
  });
  return ids[0] ?? 0;
}

/**
 * Borra los pedidos en borrador creados después de `afterId` (los de la propia
 * corrida) y devuelve sus referencias. La división deja la mesa con dos cuentas
 * en borrador y, sin esto, cada corrida consume una mesa libre.
 */
export async function deleteDraftOrdersSince(page, afterId) {
  const orders = await callKw(
    page,
    "pos.order",
    "search_read",
    [[["id", ">", afterId], ["state", "=", "draft"]]],
    { fields: ["pos_reference"], order: "id" }
  );
  if (!orders.length) {
    return [];
  }
  await callKw(page, "pos.order", "unlink", [orders.map((o) => o.id)]);
  return orders.map((o) => o.pos_reference);
}

/** Abre una cuenta abierta desde la lista de Cuentas. */
export async function loadOpenOrder(page, tableNo = 1) {
  await gotoPosRoute(page, "/ticket");
  await page.getByText(new RegExp(`T ${tableNo} - POS/`)).first().click();
  await page.waitForTimeout(3_000);
  await page.getByRole("button", { name: /Cargar orden/ }).first().click();
  await page.waitForTimeout(8_000);
}
