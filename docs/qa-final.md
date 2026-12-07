# QA final — POS La Recaída

Fecha: 2026-12-07
Alcance: `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config`, `la_recaida_employees`, `la_recaida_pos_admin`.
Base de pruebas: `odoo_pos_staging` + validación en producción `odoo_pos`.

## Resultado general

**Aprobado con observaciones.** Las 8 fases funcionales están implementadas y desplegadas. No hay enlaces al backend de Odoo desde el rail ni desde la consola del POS.

## Pruebas ejecutadas

| Área | Prueba | Resultado |
|---|---|---|
| Acceso | Cajero no puede abrir consola ni ejecutar acciones de encargado | OK |
| Carta | Producto nuevo con IVA 16 % incluido, multi-categoría, costo, barcode e imagen | OK |
| Carta | Archivar producto con orden draft abierta se bloquea | OK |
| Personal | Alta, rol, PIN, archivar/reactivar y permisos | OK |
| Impresión | Crear, probar, editar y eliminar impresora KDS | OK |
| KDS | Avanzar comanda y Recall a “Por preparar” | OK |
| Inventario | Ajuste por ubicación, mínimo y 86 automático | OK |
| Caja | Venta real de Caguama: $70 total, $9.66 IVA, pago efectivo validado | OK |
| Reportes | Hoy/7 días/Mes, pagos, empleados, productos, horas y turnos | OK |
| Corte Z | Datos de sesión, pagos y diferencias; botón de impresión | OK |
| Configuración | 8 secciones, guardar, exportar e importar JSON | OK |
| Sistema | Versión, turno, última venta, auditoría y último respaldo | OK |
| Respaldo | `pg_dump` real y actualización de `la_recaida.backup.last` | OK |

## Evidencia técnica

- Venta pagada en staging: `La Recaída Bar - 000002`, estado `paid`, total **$70.00**, IVA **$9.66**, mesa 3, empleado Administrator.
- Impuesto 16 % incluido: `$100.00 → $86.21 base + $13.79 IVA`.
- Inventario: 10 unidades → mínimo 5 → ajuste a 2 → 86 automático; luego reactivación.
- Configuración: export ~1.1 KB, import validado, guardado sin tocar campos sin cambios.
- Respaldo producción: `odoo_pos_20261207_105008.dump` (6.9 MB).
- `NO_BACKEND_LINKS`: sin `/odoo/` en el código del rail ni la consola.
- JS, XML, Python, Ruff y `git diff --check`: OK.

## Permisos verificados

Cajero denegado en:

- `lr_catalog_save`, `lr_catalog_archive`
- `lr_inventory_save`, `lr_inventory_set_auto`
- `lr_config_save`, `lr_config_export`
- `lr_reports_data`, `lr_system_data`
- `lr_admin_printer_save`, `lr_admin_set_station`

## Observaciones

1. `auditlog 20.0.2.0.2` registra `Model auditlog.log.line.view has no table` al arrancar. Es un aviso de la versión OCA; no impide operar.
2. El respaldo automático aún depende de programar `scripts/backup_odoo.sh` en cron; el script y el estado ya están listos.
3. Las etiquetas de algunas selecciones de configuración salen en inglés porque provienen del campo estándar de Odoo (`Daily`, `Tax-Included Price`).
4. Las ventas históricas anteriores al ajuste de IVA muestran impuesto $0; las nuevas ya calculan 16 %.
5. Las pruebas fueron manuales/asistidas (shell Odoo + navegador real), no una suite automatizada formal; no se añadieron tests al repositorio.
