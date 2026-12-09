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
- No añadas MCP: `mcp.allowedServers` está limitado a `codegraph` y `odoo-db`.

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
- Invariantes de negocio: `docs/pos-invariantes.md` (20, con verificación SQL/test/QA).
  Todo cambio que toque órdenes, pagos, sesiones, KDS o impresión se revisa contra esa
  lista; una violación es un bug aunque compile y pase lint.
- Las reglas duras del dominio viven en `.omp/RULES.md` (siempre activas, también para
  subagentes). Si cambian, se editan allá, no aquí.
