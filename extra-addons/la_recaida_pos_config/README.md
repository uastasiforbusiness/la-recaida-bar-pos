# La Recaida POS Config

Centro de control del POS La Recaida. Reune los ajustes del punto de venta en una sola pagina del backend.

## Acceso

Abre **Punto de Venta > Configuracion La Recaida**. El panel muestra ocho secciones: general, salon, carta, impresion, cobros, usuarios, apariencia y operacion. El selector superior elige el `pos.config` sobre el que se aplican los cambios.

## Campos propios

El modulo anade dos campos en `pos.config`:

- `lr_theme`: `dark` o `light`. `pos_shell.css` aplica la paleta clara cuando el valor es `light`.
- `lr_floor_view`: `kanban` o `grid`. `pos_shell.js` aplica el valor al iniciar el POS, antes de leer `localStorage`.

Odoo 20 carga todos los campos de `pos.config` al abrir una sesion (`pos.load.mixin`, `load_pos_data_force_loading = True`). No hacen falta mapas ni sincronizacion adicional.

## Respaldo

- **Exportar configuracion (JSON)** descarga `pos.config`, las impresoras `kds.printer`, la estacion KDS de cada `pos.category` y los parametros `la_recaida.*`.
- **Importar configuracion (JSON)** aplica solo los campos reconocidos. El archivo debe tener `format = la_recaida_pos_config.v1`. La importacion es idempotente.
- Los flags `module_*` no se exportan. Cambiarlos con una sesion abierta esta prohibido por Odoo.

## Checklist de apertura

Las cuatro casillas de la seccion 8 se guardan en `ir.config_parameter` con claves `la_recaida.pos_config.check.*.<config_id>`. El valor es por POS y sobrevive a reinicios.

## Permisos

| Grupo | Acceso |
| --- | --- |
| `base.group_system` | Panel completo, exportar e importar |
| `group_lr_config_manager` | Panel completo, exportar e importar |
| `group_lr_config_viewer` | Solo lectura; los botones de respaldo no aparecen |

El grupo de lectura implica `point_of_sale.group_pos_user` y recibe acceso de lectura sobre `ir.asset`. Ambos son necesarios para abrir el formulario de ajustes de Odoo 20 con un usuario que no es administrador.

## Instalacion

El modulo ya esta instalado en la base `odoo_pos`. Para instalarlo en otra base:

```bash
docker compose stop odoo
docker compose run --rm -T odoo odoo -i la_recaida_pos_config -d <base> --stop-after-init --no-http
docker compose start odoo
```
