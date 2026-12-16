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

1. `auditlog 20.0.2.0.2` fue adaptado a `_table_sql` de Odoo 20; el aviso de tabla desapareció y la vista funciona.
2. El respaldo automático aún depende de programar `scripts/backup_odoo.sh` en cron; el script y el estado ya están listos.
3. Las etiquetas de algunas selecciones de configuración salen en inglés porque provienen del campo estándar de Odoo (`Daily`, `Tax-Included Price`).
4. Las ventas históricas anteriores al ajuste de IVA muestran impuesto $0; las nuevas ya calculan 16 %.
5. Se añadieron 8 pruebas Odoo (`TestAdminServices`) y pasan: 0 fallos, 0 errores. El resto sigue siendo QA manual/asistida en navegador.

## Checklist previa a entrega — auditoría (I23)

Ejecutar en cada entrega que toque órdenes, pagos, sesiones, gaveta, propinas o impresión.
Las consultas son **solo lectura** (MCP `odoo-db` o cliente SQL de lectura); ninguna escribe.

1. Tests del módulo (con Odoo detenido para evitar bloqueos):
   ```bash
   docker compose stop odoo
   docker compose run --rm --no-deps -T odoo bash -lc 'odoo -d odoo_pos \
     -u la_recaida_audit --test-tags /la_recaida_audit --stop-after-init --no-http \
     --db_host="$HOST" --db_user="$USER" --db_password="$PASSWORD"'
   docker compose start odoo
   ```
2. Eventos sin sello o con retención menor a 5 años — **esperado 0 filas**:
   ```sql
   SELECT id, name, occurred_at, retention_until
   FROM lr_audit_event
   WHERE hash_self IS NULL OR hash_prev IS NULL
      OR retention_until < (occurred_at::date + interval '5 years');
   ```
3. Eventos que exigen aprobador y no lo tienen, o lo tienen igual al ejecutor —
   **esperado 0 filas**:
   ```sql
   SELECT e.id, e.name, e.employee_id, e.approver_id, k.code
   FROM lr_audit_event e
   JOIN lr_audit_kind k ON k.id = e.kind_id
   WHERE k.requires_approver
     AND (e.approver_id IS NULL OR e.approver_id = e.employee_id);
   ```
4. Eventos con importe sin moneda o con retención nula — **esperado 0 filas**:
   ```sql
   SELECT id, name FROM lr_audit_event
   WHERE (amount <> 0 AND currency_id IS NULL) OR retention_until IS NULL;
   ```
5. Paquete de evidencia: en **Auditoría La Recaída > Paquetes de evidencia**, generar el
   periodo y pulsar **Verificar cadena** → `verified`; descargar el ZIP y comparar el
   archivo `eventos.csv` con la base (conteo y cabeza) según el README.
6. Revisión diaria: en **Auditoría La Recaída > Revisión diaria**, abrir la revisión
   pendiente del día, **Cargar excepciones**, marcar o justificar cada línea y
   **Confirmar revisión**. Debe quedar en `Revisada` con usuario y hora; un día sin
   excepciones también se puede confirmar. Repetir la carga no duplica líneas.
7. Dashboards: con un usuario de cada grupo, abrir **Dashboard del dueño** (gestión) y
   **Dashboard del encargado** (lectura). Comprobar que un encargado no ve el del dueño y
   que ambos muestran cifras del periodo, sin errores en consola.

Si cualquier consulta devuelve filas, **no se entrega**: se documenta el evento afectado y
se revisa si hubo escritura fuera del ORM (I20). No se corrigen ni se borran eventos para
“cuadrar” la consulta.
