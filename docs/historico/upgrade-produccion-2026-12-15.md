# Upgrade de producción `odoo_pos` — 2026-12-15 21:19 local

## Motivo

Cargar en producción los cambios posteriores al upgrade del mismo día a las 13:19 local:
fases de cierre de pendientes (auditoría, bloqueos, reportes con propina separada,
inventario desacoplado del KDS y pantallas de consola) y el ajuste de consola que
muestra “Venta sin propina”, “Propina” y “Total cobrado”.

Registro anterior del refactor: `docs/historico/etapas-3-6-2026-12-15.md`.

## Respaldo previo

- `/home/recaida/backups/odoo_pos_20261215_211923.dump` (9.1 MB)
- `/home/recaida/backups/odoo_pos_20261215_211923_filestore.tar.gz` (23 MB)
- `/home/recaida/backups/odoo_pos_20261215_211923.sha256`; checksums verificados OK.
- `la_recaida.backup.last` actualizado a `20261215_211923` con `scripts/backup_odoo.sh`.
- La copia externa no estaba configurada (`BACKUP_RSYNC_TARGET` / `BACKUP_RCLONE_REMOTE` vacíos).

## Procedimiento

1. Se detuvo temporalmente `uastasi-odoo20` para ejecutar el upgrade sin escrituras concurrentes.
2. Se actualizaron 10 módulos con `docker compose run --rm odoo ... -u`:
   `la_recaida_audit`, `la_recaida_branding`, `la_recaida_cash`, `la_recaida_employees`,
   `la_recaida_inventory`, `la_recaida_kds`, `la_recaida_pos_admin`, `la_recaida_pos_config`,
   `la_recaida_pos_ops`, `la_recaida_pos_standard`.
3. El proceso terminó con `UPGRADE_EXIT=0`; los 10 módulos cargaron y el registro se cerró
   en 8.20 s. Se reinició `uastasi-odoo20`.

## Verificación

- `uastasi-odoo20`: `healthy`; `http://127.0.0.1:8069/web/login` y
  `https://127.0.0.1:8443/web/login` responden `200`.
- Logs de `odoo_pos` tras el arranque: sin `ERROR` ni `CRITICAL` para esa base.
- Los 12 módulos `la_recaida_*` siguen `installed` con sus versiones.
- La sesión POS 194 continúa `opened` (config 2).
- `cron_lr_auto_86` sigue en `la_recaida_inventory`; los XMLID de gaveta están en
  `la_recaida_cash`.
- Warnings preexistentes del upgrade: `markdown2` no instalado y aviso de acceso de la
  vista con el campo `lr_margin` (`la_recaida_inventory`).
- Semgrep `1.189.0` instalado con `pipx`; sus 16 hallazgos iniciales se revisaron después
  del upgrade y se corrigieron en `la_recaida_kds` y `la_recaida_pos_admin`. El escaneo
  final quedó en 0 hallazgos; esas correcciones no se aplicaron a producción con un nuevo
  upgrade en ese momento.

## Segundo upgrade — 2026-12-15 21:36 local

- Respaldo previo: `/home/recaida/backups/odoo_pos_20261215_213635.dump`,
  `_filestore.tar.gz` y `.sha256`; checksums OK; `la_recaida.backup.last=20261215_213635`.
- Se detuvo `uastasi-odoo20`, se actualizaron `la_recaida_kds` y `la_recaida_pos_admin`
  (`UPGRADE_EXIT=0`) para activar las correcciones de semgrep y se reinició el servicio.
- Verificación: contenedor `healthy`; `8069` y `8443` responden `200`; sin `ERROR` ni
  `CRITICAL` en logs de `odoo_pos`; sesión 194 continúa `opened`.
- Prueba en navegador sobre producción: Consola → Reportes → Imprimir Z de la sesión
  `La Recaída Bar/00148`. La ventana “Corte Z” mostró totales (Órdenes 3, Venta sin
  propina $70.00, Impuestos $9.66), forma de pago Efectivo $70.00 y personal; sin
  entidades escapadas, `undefined` ni `NaN`; captura temporal revisada y eliminada.
