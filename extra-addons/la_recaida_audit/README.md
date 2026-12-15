# La Recaída Audit

Auditoría inmutable de operaciones POS: eventos, revisión, reportes de excepción y paquetes de evidencia.

## Dependencias

Depende de `point_of_sale`, `pos_hr`, `auditlog` y los módulos de operaciones, personal, KDS e inventario declarados en el manifest.

## Configuración

Configura umbrales y retención desde los ajustes de auditoría. La retención mínima se aplica por validación del modelo. Configura entrega de resúmenes por compañía cuando se requiera.

## Datos

`data/` instala secuencias, cron y catálogos de tipos y motivos de auditoría. Los eventos son append-only; no editar ni eliminar eventos existentes.

Parte del ecosistema La Recaída POS.
