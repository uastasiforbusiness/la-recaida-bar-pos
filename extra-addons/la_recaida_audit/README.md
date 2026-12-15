# La Recaída Audit

Auditoría inmutable de operaciones POS: eventos, revisión, reportes de excepción y paquetes de evidencia.

## Dependencias

Depende de `point_of_sale`, `pos_hr`, `auditlog`, `la_recaida_base` y los módulos de operaciones, personal, KDS e inventario declarados en el manifest. Ya no depende de `la_recaida_pos_admin`: la consola depende de auditoría.

También es dueño de los RPC de reportes de la consola (`lr_reports_data`, `lr_session_z`, `lr_reports_csv`, `lr_reports_pdf`) y del grupo `group_lr_audit_viewer`, que abre la consola directo en la pestaña de Auditoría. La UI del panel vive en `la_recaida_pos_admin` (dueño del shell).

## Configuración

Configura umbrales y retención desde los ajustes de auditoría. La retención mínima se aplica por validación del modelo. Configura entrega de resúmenes por compañía cuando se requiera.

## Datos

`data/` instala secuencias, cron y catálogos de tipos y motivos de auditoría. Los eventos son append-only; no editar ni eliminar eventos existentes.

Parte del ecosistema La Recaída POS.
