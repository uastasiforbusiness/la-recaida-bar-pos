"""Configura el salón, los servicios sin mesa y la pantalla de entrada del POS.

Modelo operativo:

- **Salón**: único piso con mesas (6 mesas de 4 asientos). Es el que dibuja
  `pos_restaurant` en la pantalla de mesas.
- **Barra y para llevar**: no usan piso ni mesa. Los gestiona el POS base como
  *órdenes flotantes* (orden sin mesa con nombre), elegidas con presets nativos
  de Odoo 20: "Barra" y "Para llevar". Permite varias cuentas abiertas a la vez
  (cada una con su nombre) y quedan distinguibles en órdenes y reportes.
- **Carta primero**: `default_screen = "register"`, así la caja abre en la
  pantalla de venta y el Salón queda como módulo de contexto.

El script deja el sistema en ese estado deseado:

1. Asegura el piso "Salón Principal" y sus 6 mesas.
2. Elimina pisos sobrantes sin órdenes (si tienen órdenes, los archiva).
3. Crea/reactiva los presets "Salón" (predeterminado), "Barra" y "Para llevar"
   (renombra los antiguos "Dine In" y "Takeout").
4. Deja en la caja solo el piso del salón, los tres presets y la entrada en la
   carta.

Idempotente. No borra pisos con historial.

Uso dentro de odoo shell (desde la raíz del repo):

    DRY_RUN=1 odoo shell -d odoo_pos --no-http \
        < scripts/la_recaida_setup_floors.py
    CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos --no-http \
        < scripts/la_recaida_setup_floors.py

Odoo no permite activar/desactivar, ligar ni borrar pisos mientras la caja
tiene una sesión abierta. Esos pasos quedan como PENDIENTE y se aplican al
repetir el script con la sesión cerrada; los presets sí se aplican en caliente
(visibles al recargar la caja).
"""
import os
import uuid
from typing import Any, cast

# `env` lo inyecta `odoo shell` antes de ejecutar el archivo.
env = cast(Any, globals().get("env"))

DRY_RUN = os.environ.get("DRY_RUN") == "1"
CONFIRMED = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"

POS_CONFIG_NAME = "La Recaída Bar"
FLOOR_NAME = "Salón Principal"
FLOOR_SEQUENCE = 1
FLOOR_BG_COLOR = "texture-wood-v"
TABLE_COUNT = 6
TABLE_SEATS = 4

PRESETS = (
    {"name": "Salón", "identification": "none", "aliases": ("Dine In",)},
    {"name": "Barra", "identification": "name", "aliases": ()},
    {"name": "Para llevar", "identification": "name", "aliases": ("Takeout",)},
)
DEFAULT_PRESET = "Salón"

if not (DRY_RUN or CONFIRMED):
    raise SystemExit(
        "Solo lectura: pasa CONFIRM_DESTRUCTIVE=1 para aplicar, o DRY_RUN=1 "
        "para inspeccionar sin cambiar nada."
    )

pos_config = env["pos.config"].search(
    [("name", "=", POS_CONFIG_NAME), ("company_id", "=", env.company.id)], limit=1
)
if not pos_config:
    raise SystemExit(f"No existe la configuración POS {POS_CONFIG_NAME!r}.")

open_sessions = env["pos.session"].search(
    [("config_id", "=", pos_config.id), ("state", "!=", "closed")]
)
if open_sessions:
    print(
        f"AVISO: sesión POS abierta ({open_sessions[0].name}). Los presets se "
        "aplican en caliente (recargar la caja); los cambios de pisos quedan "
        "pendientes para la siguiente corrida con la caja cerrada."
    )

pending: list[str] = []
floors = env["restaurant.floor"]
tables = env["restaurant.table"]
orders = env["pos.order"]


def table_layout(left: int, top: int) -> dict[str, Any]:
    return {
        "uuid": uuid.uuid4().hex[:16],
        "color": "green",
        "shape": "square",
        "width": 90,
        "height": 90,
        "left": left,
        "top": top,
    }


# ---------------------------------------------------------------- piso del salón
floor = floors.search([("name", "=", FLOOR_NAME)], limit=1)
values = {"sequence": FLOOR_SEQUENCE, "floor_plan_layout": {"bgColor": FLOOR_BG_COLOR}}
if floor:
    if not floor.active:
        if open_sessions:
            pending.append(f"reactivar piso {FLOOR_NAME!r}")
        else:
            values["active"] = True
    floor.write(values)
else:
    floor = floors.create({"name": FLOOR_NAME, "active": True, **values})
print(f"PISO {floor.id} {floor.name}: {'activo' if floor.active else 'archivado'}")

for number in range(1, TABLE_COUNT + 1):
    table = tables.with_context(active_test=False).search(
        [("floor_id", "=", floor.id), ("table_number", "=", number)], limit=1
    )
    table_values = {
        "floor_id": floor.id,
        "table_number": number,
        "seats": TABLE_SEATS,
        "active": True,
    }
    if table:
        if not table.floor_plan_layout:
            table_values["floor_plan_layout"] = table_layout(
                100 + ((number - 1) % 3) * 180, 100 + ((number - 1) // 3) * 180
            )
        table.write(table_values)
    else:
        table = tables.create(
            {
                **table_values,
                "floor_plan_layout": table_layout(
                    100 + ((number - 1) % 3) * 180,
                    100 + ((number - 1) // 3) * 180,
                ),
            }
        )

# ------------------------------------------- pisos sobrantes (barra y sobrantes)
# Barra y para llevar no llevan piso: van como órdenes sin mesa con preset.
# Se capturan los datos antes de borrar: unlink invalida el recordset.
stale_floors = [
    {
        "id": stale.id,
        "name": stale.name,
        "tables": len(stale.with_context(active_test=False).table_ids),
    }
    for stale in floors.with_context(active_test=False).search(
        [("name", "!=", FLOOR_NAME)]
    )
]
for row in stale_floors:
    stale = floors.with_context(active_test=False).browse(row["id"]).exists()
    if not stale:
        continue
    if orders.search_count([("table_id.floor_id", "=", stale.id)]):
        action = "archivar"
    else:
        action = "borrar"
    if open_sessions:
        pending.append(f"{action} piso {row['name']!r} ({row['tables']} mesas)")
        print(f"PISO {stale.id} {row['name']}: pendiente ({action})")
        continue
    if action == "borrar":
        stale.with_context(active_test=False).table_ids.unlink()
        stale.unlink()
        print(f"PISO {row['name']}: borrado ({row['tables']} mesas sin órdenes)")
    else:
        stale.with_context(active_test=False).table_ids.write({"active": False})
        stale.write({"active": False})
        print(f"PISO {row['name']}: archivado (tiene órdenes)")

# --------------------------------------------------------------------- presets
presets = env["pos.preset"]
preset_ids: list[int] = []
default_preset: Any = False
active_langs = env["res.lang"].search([("active", "=", True)]).mapped("code")
for spec in PRESETS:
    old_names = [n for n in (spec["name"], *spec["aliases"]) if n]
    preset = presets.search([("name", "in", old_names)], limit=1)
    values = {
        "name": spec["name"],
        "identification": spec["identification"],
        "use_timing": False,
    }
    if preset:
        preset.write(values)
    else:
        preset = presets.create(values)
    # El nombre del preset es una etiqueta del negocio, no un término a
    # traducir: se fija igual en todos los idiomas activos para que la caja en
    # español no muestre traducciones viejas ("Comer en el local").
    for lang in active_langs:
        if lang != env.lang:
            preset.with_context(lang=lang).write({"name": spec["name"]})
    preset_ids.append(preset.id)
    if spec["name"] == DEFAULT_PRESET:
        default_preset = preset
    print(f"PRESET {preset.id} {preset.name} identificacion={preset.identification}")

pos_config.write(
    {
        "use_presets": True,
        "default_preset_id": default_preset.id,
        "available_preset_ids": [(6, 0, preset_ids)],
        # La carta es la pantalla de entrada; el Salón es un módulo de contexto.
        "default_screen": "register",
    }
)

if DRY_RUN:
    env.cr.rollback()
    print("DRY_RUN: rollback, sin cambios")
else:
    env.cr.commit()

# --------------------------------------------------------------------- resumen
print("RESUMEN")
config = env["pos.config"].browse(pos_config.id).exists()
print("  POS config:", config.id, "-", config.name)
if DRY_RUN:
    print("  (valores de la corrida; se revirtieron)")
else:
    print("  use_presets:", config.use_presets, "default:", config.default_preset_id.name)
    print("  Pantalla de entrada:", config.default_screen)
    print("  Presets disponibles:", ", ".join(config.available_preset_ids.mapped("name")))
    for active_floor in config.floor_ids.filtered("active").sorted("sequence"):
        count = tables.search_count([("floor_id", "=", active_floor.id), ("active", "=", True)])
        print(f"  Piso {active_floor.name}: {count} mesas activas")
if pending:
    print("  PENDIENTE (cerrar la caja y repetir):", "; ".join(pending))
