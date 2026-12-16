# Arquitectura actual — snapshot

> **Actualizado 2026-12-15 (Etapas 3–6):** el grafo y la tabla de abajo son el snapshot
> de `c856e96`. Estado vigente: `base` (20.0.3.0.0), `cash` y `catalog` creados;
> `inventory` ya no depende de `pos_admin` (pantalla, campo `lr_auto_86`, cron y hook
> `pos.order` son suyos); `audit` ya no depende de `pos_admin` — es `pos_admin → audit`
> (los RPC `lr_reports_*`/`lr_session_z` viven en `audit/models/pos_config_reports.py`;
> la UI del panel de auditoría quedó en `pos_admin` como extensión del shell).
> Actualizado 2026-12-16: el rail/shell del POS (`pos_sidebar.js`, `pos_shell.js/xml/css`)
> y los parches de rail (`menu_filter`, `order_type`, `table_status`) se movieron a
> `pos_admin`; las RPC de dominio siguen en `pos_config`/`pos_ops`. `pos_admin` ya no
> define `lr_min_stock`/`lr_86_*` (viven en `inventory`), `branding` ya no depende de
> `catalog` ni contiene lógica de cobro/recibo, y `pos_standard` depende de `inventory`.
> `pos_config → cash` es una dependencia real por los campos related de caja en ajustes.
> Detalle histórico: `docs/historico/etapas-3-6-2026-12-15.md`.
>
> **Cierre de pendientes (2026-12-16) y acción del usuario:** las fases 0–6 sin CFDI
> quedaron implementadas y probadas en `odoo_pos_refactor` (auditoría, bloqueos, scripts,
> reportes sin propina, inventario desacoplado, pantallas movidas, respaldo externo y
> restore drill). Queda pendiente que el usuario defina el destino remoto de respaldo en
> `.env` (`BACKUP_RSYNC_TARGET` o `BACKUP_RCLONE_REMOTE`) y programe el cron diario; además,
> actualizar `odoo_pos` (producción) requiere respaldo previo y confirmación explícita. No
> se ejecutó ningún cambio en producción.

- **Fecha:** 2026-12-14
- **Commit base:** `c856e96` (`main`)
- **Árbol de trabajo:** contiene cambios y artefactos locales sin commit; este documento
  describe el código observado en el snapshot, no la arquitectura objetivo.
- **Wiki detallada:** `docs/codewiki/` (generada en el mismo snapshot; 29k líneas de
  referencia por dominio).
- **Riesgos y verificación:** `docs/pos-invariantes.md` (I1–I23).

Este es un documento de estado. La arquitectura a la que se migra y las reglas de
ubicación están en `AGENTS.md` (§ Arquitectura objetivo). No tomar los acoplamientos de
abajo como diseño deseado: son deuda a eliminar por etapas.

## Grafo de dependencias propio

Solo se muestran dependencias entre módulos `la_recaida_*`; las dependencias de Odoo
(`point_of_sale`, `stock`, `hr`, `pos_hr`, `l10n_mx`, etc.) están en cada manifiesto.

```mermaid
flowchart TD
    KDS["la_recaida_kds"]
    Branding["la_recaida_branding"]
    PosConfig["la_recaida_pos_config"]
    Employees["la_recaida_employees"]
    PosOps["la_recaida_pos_ops"]
    PosAdmin["la_recaida_pos_admin"]
    Inventory["la_recaida_inventory"]
    Audit["la_recaida_audit"]
    Standard["la_recaida_pos_standard"]

    PosConfig --> KDS
    PosConfig --> Branding

    Employees --> Branding

    PosOps --> Branding
    PosOps --> KDS
    PosOps --> PosConfig
    PosOps --> Employees

    PosAdmin --> Branding
    PosAdmin --> KDS
    PosAdmin --> PosConfig
    PosAdmin --> Employees
    PosAdmin --> PosOps

    Inventory --> KDS
    Inventory --> PosOps
    Inventory --> PosAdmin

    Audit --> Branding
    Audit --> PosOps
    Audit --> PosAdmin
    Audit --> Employees
    Audit --> KDS
    Audit --> Inventory

    Standard --> Branding
    Standard --> KDS
    Standard --> PosConfig
    Standard --> Employees
    Standard --> PosOps
    Standard --> PosAdmin
```

Puntos estructurales verificados contra los manifiestos:

- `inventory → pos_admin` y `audit → pos_admin` son aristas de lógica hacia la UI de
  consola; impiden mover reportes a `audit` sin crear un ciclo.
- `audit` ya depende de todos los dominios operativos, incluido `inventory`; el plan debe
  considerar esa arista al invertir dependencias, no solo las dos de R3.
- `pos_admin → pos_config` y `pos_ops → pos_config` hacen que el centro de configuración
  sea una dependencia compartida; no es un módulo de dominio puro.
- `pos_standard` depende de `pos_admin` y es el último del grupo; cualquier cambio en
  `pos_admin` arrastra al estándar.

## Responsabilidades observadas por archivo

| Módulo | Implementación principal | Contenido que no corresponde a su nombre |
|---|---|---|
| `branding` | `static/src/js/pos_sidebar.js` (1458 líneas), `static/src/js/catalog_screen.js`, `models/pos_order.py`, `models/res_users.py`, `models/lr_dates.py` | Autoridad de manager (`lr_is_pos_manager`), fechas compartidas, pantalla de carta, shell completo y modelos de negocio |
| `employees` | `models/hr_employee.py` (1222 líneas), `models/cash_drawer.py`, `models/pos_session.py`, `static/src/js/pos_blind_close.js` | Caja, gaveta, cierre ciego y reglas de sesión además de RRHH/roles/PIN |
| `pos_ops` | `models/split_check.py` (436), `models/reservation.py` (380), `models/table_state.py` (210), tours QA | Operación de mesas/cuentas; correcto como dominio, pero depende de la UI (`branding`) |
| `kds` | `models/pos_order_line.py` (368), `models/kds_printer.py` (279) | KDS y `kds.printer`; los RPC de impresora de la consola siguen en `pos_admin` |
| `inventory` | `models/pos_config.py` (753), `models/lr_consume_event.py` (453), `models/lr_inventory_86.py` | Dueño de 86 y procedencia, pero la base de 86/auto-stock está en `pos_admin` |
| `audit` | `models/lr_audit_report.py` (1277), `models/pos_config.py` (511), `models/lr_audit_event.py` | Eventos, cadena, reportes y panel; su JS importa `pos_admin` y `branding` |
| `pos_admin` | `models/pos_config.py` (1725 líneas), `models/pos_order.py`, `data/ir_cron.xml`, assets `inventory_screen.*` | Consola + inventario/86 + impresoras + reportes + RPC de múltiples dominios |
| `pos_config` | `models/res_config_settings.py` (268), `models/lr_config_import.py` (212), `models/lr_pos_menu.py` (193) | Centro de configuración backend; comparte `CHECK_PARAMS` con `pos_admin` |
| `pos_standard` | `models/lr_pos_standard.py`, `models/pos_config.py` | Activación/toggles; depende de `pos_admin` y de los dominios operativos |

## Acoplamientos y duplicaciones inventariadas

1. **Imports Python cruzados**
   - `la_recaida_pos_admin/models/pos_config.py:13` importa
     `la_recaida_branding.models.lr_dates.lr_day_bounds`.
   - `la_recaida_pos_admin/models/pos_config.py:14` importa
     `la_recaida_pos_config.models.res_config_settings.CHECK_PARAMS`.
   - `la_recaida_employees/models/hr_employee.py:11` importa la misma utilidad de fechas
     de `branding`.
   - No hay `la_recaida_base`; las utilidades compartidas viven en `branding`.
2. **Assets y UI fuera de su dominio**
   - `inventory_screen.js`, `inventory_screen.xml` e `inventory_screen.css` viven en
     `la_recaida_pos_admin/static/src/`, pero su dueño funcional es `inventory`.
   - El panel de auditoría POS (`pos_audit_panel.js`) vive en `la_recaida_audit` e importa
     `@la_recaida_pos_admin/js/admin_screen` y `@la_recaida_branding/js/pos_sidebar`.
   - Varios módulos de dominio importan utilidades de `branding` (`utils`, `notify`,
     templates del shell).
3. **86 / inventario**
   - No existe una copia literal duplicada: `pos_admin` define la base de
     `lr_inventory_data`, `lr_inventory_save`, `_lr_quantities_by_product`,
     `_lr_recompute_86`, `_cron_lr_auto_86` y el campo `lr_auto_86`; `inventory` las
     extiende con procedencia y cascada.
   - El dictamen de autoridad está en
     `docs/historico/dictamen-duplicaciones-etapa0.md`.
4. **Reglas `auditlog.rule`**
   - `pos_admin` y `inventory` tienen helpers idempotentes separados para listas de
     modelos disjuntas (8 y 4 modelos). No duplican reglas en la base; el detalle y la
     decisión de consolidación posterior están en el mismo dictamen.
5. **Tamaños que motivan la Etapa 1**
   - `pos_admin/models/pos_config.py`: 1725 líneas; `employees/models/hr_employee.py`:
     1222; `inventory/models/pos_config.py`: 753; `audit/models/pos_config.py`: 511;
     `branding/static/src/js/pos_sidebar.js`: 1458.
   - Los límites de 600/400 líneas son indicadores de deuda, no un DoD aislado.

## Fuera de este snapshot

- No se ha migrado ningún campo, vista, xmlid ni dato.
- No se ha cambiado el grafo de dependencias; las etapas 2–5 lo harán con migraciones y
  verificación en `odoo_pos_refactor`.
- El checkout puede contener cambios locales ajenos a este snapshot; se preservaron.
