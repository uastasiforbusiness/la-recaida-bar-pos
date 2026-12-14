# UASTASI — Odoo 20 + POS La Recaída Bar

Stack Docker: `odoo:20.0` en `127.0.0.1:8069`, PostgreSQL 16 (`uastasi-odoo20-db`, base `odoo_pos`), nginx TLS en `:8443`. Configuración POS: **id 2**.

## Rutas
- `extra-addons/la_recaida_*`: módulos propios (Python, XML, JS Owl, SCSS).
- `extra-addons/{auditlog,auto_backup,web_dark_mode,web_responsive}`: terceros; no editar.
- `scripts/`: operación (`la_recaida_setup.py`, `backup_odoo.sh`, `mcp_dsn.py`).
- `config/`, `docker-compose.yml`: despliegue. `docs/`: referencia.

## Antes de editar
1. Relaciones o impacto → `codegraph_explore` (MCP) o `codegraph callers|callees|impact`; no leas archivos completos.
2. Navegación → `lsp` (hover, definition, references, diagnostics) y `find`.
3. Cambios estructurales → `ast_grep` / `ast_edit`; ediciones con contexto mínimo.
4. Reglas Odoo: lee `skill://odoo-guidelines`, `odoo-web-guidelines`, `odoo-security` u `odoo-stable-policy` según el archivo.

## Límites
- Prohibido escribir en la BD fuera de Odoo o de `scripts/`: el MCP `odoo-db` es de solo lectura (máx. 200 filas) y toma el DSN de `.env`.
- No uses `psql` ni `docker exec ... psql` para mutar datos; usa el ORM, `data/` o un script idempotente.
- No edites addons de terceros; hereda o parchea desde un módulo propio.
- Secretos: `.env` y `config/odoo.conf` están ignorados. Nunca los pegues en código, commits, logs ni `.omp/*.json`.
- No añadas MCP: `mcp.allowedServers` está limitado a `codegraph`, `odoo-db` y `playwright`.

## Verificación antes de cerrar
- `ruff check extra-addons/la_recaida_* scripts`
- `ty check extra-addons/la_recaida_* scripts` (los imports de Odoo se ignoran por diseño)
- `oxlint extra-addons/la_recaida_*/static/src/js`
- `lsp diagnostics` sobre los archivos tocados.
- Semgrep si existe: `semgrep scan --config=auto --error extra-addons/la_recaida_* scripts`
- Tests Odoo en el contenedor: `docker compose exec odoo odoo -d odoo_pos --test-tags /<modulo> --stop-after-init`
- No reinicies contenedores ni ejecutes `setup.sh` sin pedirlo.

## Base de datos
`odoo_pos` es la base de producción local. Consultas de solo lectura vía MCP `odoo-db`; para cambios usa la UI de Odoo o un script con `CONFIRM_DESTRUCTIVE=1`.

## Dominio POS restaurante
- Reglas de negocio (mesas, comandas, cuentas, propinas, IVA incluido, arqueo, KDS,
  impresión): lee `skill://pos-restaurante` antes de tocar cualquier flujo del POS.
- Mapa técnico Odoo 20 verificado y flujo de verificación obligatoria: lee
  `skill://odoo-pos-20` antes de escribir Python/OWL/XML del POS.
- Fuente de referencia de Odoo 20 (solo lectura, gitignored): `reference/odoo-20.0/`.
  Créala/actualízala con `scripts/fetch-odoo-src.sh`. Ante duda de modelo, campo, ruta o
  API: grep en el fuente o `ir_model_fields` vía MCP `odoo-db`. Prohibido afirmar de
  memoria o copiar snippets de Odoo 17/18/19; si no se puede verificar, declararlo.
- Invariantes de negocio: `docs/pos-invariantes.md` (23, con verificación SQL/test/QA).
  Todo cambio que toque órdenes, pagos, sesiones, KDS o impresión se revisa contra esa
  lista; una violación es un bug aunque compile y pase lint.

## Arquitectura objetivo (regla de ubicación)

La UI consume dominios; los dominios nunca dependen de la UI. Cada cambio nuevo va en el
módulo dueño de su concern, no en el módulo donde hoy viva por accidente.

| Módulo | Dueño de | No debe contener |
|---|---|---|
| `la_recaida_base` (Etapa 3) | Fechas, permisos base, tokens CSS compartidos | Lógica de POS o de negocio |
| `la_recaida_branding` | Identidad visual, tema, fuentes, logo | CRUD de carta, caja, inventario, shell de consola |
| `la_recaida_pos_ops` | Mesas, cuentas, comandas de servicio, división, reservas | Shell global de consola |
| `la_recaida_employees` | RRHH, turnos, roles, capacidades y PIN | Caja, gaveta, depósitos, arqueo |
| `la_recaida_kds` | Comandas de preparación, estaciones, impresoras KDS y envío | Lógica de inventario, caja o consola |
| `la_recaida_inventory` | Recetas, stock, mermas, conteos, 86 y su procedencia | Pantallas globales de otros dominios |
| `la_recaida_audit` | Eventos inmutables, cadena de hash, reportes de excepción y evidencia | UI de la consola de administración |
| `la_recaida_pos_admin` | Shell/rail de consola, coordinación y RPC de consola | Reglas de dominio propias de inventario, caja o catálogo |
| `la_recaida_pos_config` | Centro de configuración backend y respaldo | Operación de mesas o cobro |
| `la_recaida_pos_standard` | Activación y toggles del estándar del bar | Implementación de dominios |
| `la_recaida_cash` (Etapa 3) | Gaveta, cierre ciego, depósitos y RPC de caja | RRHH o PIN |
| `la_recaida_catalog` (Etapa 3) | Carta, precios, archivo y disponibilidad de catálogo | Branding visual |

Reglas obligatorias:

1. Un RPC pertenece al dominio que ejecuta la operación. `pos_admin` solo lo consume; si
   necesita orquestar dos dominios, el método queda en el dueño o en un bridge declarado.
2. Un dominio no importa Python, XML ni JS de un módulo que dependa de él. Lo compartido
   vive en `base`; si no existe todavía, se documenta la deuda y no se crea otra arista.
3. Las vistas, seguridad, crons y campos que se muevan entre módulos se migran con un
   script idempotente probado primero en `odoo_pos_refactor`; nunca con `psql` ni editando
   `ir_model_data` a mano en producción.
4. No se añade lógica de negocio nueva a `branding` ni a `employees` (salvo personal/RRHH).
   Tampoco se añaden métodos de inventario, impresoras o caja en `pos_admin`.
5. Toda pantalla o componente nuevo va en el módulo dueño de la pantalla y se registra en
   sus assets; `branding` conserva solo tokens, tema y logo.
6. Los estados actuales de acoplamiento están inventariados en
   `docs/arquitectura-actual.md`; son deuda transitoria, no precedentes.

- Reglas duras del dominio (siempre activas, también para subagentes; detalle y
  verificación en `docs/pos-invariantes.md`):
  1. IVA incluido: precio de carta = precio final; impuestos con `account.tax.compute_all`, nunca a mano.
  2. Dinero: sin floats crudos; redondeo de la moneda; Σ pagos = total; el cambio es pago negativo.
  3. Propina separada de la venta: no como producto gravado ni inflando la base imponible.
  4. Órdenes pagadas y sesiones cerradas inmutables; reembolsos como orden negativa ligada línea a línea; cancelaciones con motivo y `auditlog`.
  5. Arqueo: sobrante/faltante se registra; prohibido "cuadrar" alterando movimientos.
  6. Comandas: solo líneas nuevas o modificadas (delta), idempotentes; impresora caída jamás bloquea el cobro.
  7. Odoo 20: modelo, campo, ruta o API se verifica en `reference/odoo-20.0/` o `ir_model_fields`; nunca de memoria ni de 17/18/19.
  8. `odoo_pos` es producción: `odoo-db` solo lectura; escrituras por ORM, `data/` o scripts idempotentes con `CONFIRM_DESTRUCTIVE=1`.
  9. Cambios destructivos (`setup.sh`, `docker compose down -v`, reinicios, borrado masivo) solo con petición explícita.
  10. Core y addons de terceros intactos; secretos nunca en código, commits ni logs.
  11. Unir mesas y transferir cuentas entre mesas: permitido (reabierto el 2026-12-11 por decisión del dueño; antes bloqueado). Ocupación derivada de órdenes abiertas (I7): la mesa origen solo queda libre si no le quedan cuentas, y mover o fusionar no puede perder líneas.
  12. Auditoría inmutable (I23): los eventos de `lr.audit.event` son append-only con motivo y aprobador; no se editan ni se borran (tampoco con `sudo`), la cadena de hash se verifica y la retención mínima es de 5 años. Prohibido purgar eventos o "corregirlos" fuera del ORM.
  Si cambian, se editan aquí; `docs/pos-invariantes.md` es la referencia de verificación.
