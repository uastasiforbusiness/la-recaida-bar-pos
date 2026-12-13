import { defineConfig } from "@playwright/test";

// Por defecto apunta a la instancia de desarrollo (staging), nunca a producción.
// QA_BASE=https://127.0.0.1:8443 para probar el proxy de producción (solo lectura).
const baseURL = process.env.QA_BASE ?? "http://127.0.0.1:8070";

export default defineConfig({
  testDir: "./specs",
  timeout: 150_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  // Cada corrida deja sus capturas y trazas en test-results/<spec>/.
  outputDir: "./test-results",
  // Lista en consola + reporte HTML con capturas adjuntas de cada corrida.
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL,
    ignoreHTTPSErrors: true,
    viewport: { width: 1400, height: 900 },
    actionTimeout: 20_000,
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
});
