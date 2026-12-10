"""Corrige ``tip_product_id`` de los POS configs: debe apuntar a la variante
(product.product) de la plantilla Tips activa, nunca a un id de plantilla, y
ese producto no debe llevar impuestos de venta.

Uso dentro de odoo shell:
    DRY_RUN=1 odoo shell -d odoo_pos --no-http < scripts/fix_tip_product.py
    CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos --no-http \
        < scripts/fix_tip_product.py

Sin CONFIRM_DESTRUCTIVE=1 (y sin DRY_RUN=1) solo reporta, no muta. Aborta si
hay una sesion POS abierta salvo ALLOW_OPEN_SESSION=1 para el contexto
empresa/modulo de este script.
"""

import os
from typing import Any, cast

# `env` lo inyecta `odoo shell` antes de ejecutar el archivo.
env = cast(Any, globals().get("env"))

DRY_RUN = os.environ.get("DRY_RUN") == "1"
CONFIRMED = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"
ALLOW_OPEN_SESSION = os.environ.get("ALLOW_OPEN_SESSION") == "1"
COMPANY_NAME = "La Recaída Bar"

if not (DRY_RUN or CONFIRMED):
    raise SystemExit(
        "Solo lectura: pasa CONFIRM_DESTRUCTIVE=1 para corregir, o DRY_RUN=1 "
        "para inspeccionar sin cambiar nada."
    )

from tip_product_utils import pick_template  # noqa: E402

company = env["res.company"].search([("name", "=", COMPANY_NAME)], limit=1)
if not company:
    raise SystemExit(f"Empresa {COMPANY_NAME!r} no encontrada")

# ---- 1. plantilla Tips activa (nombre JSONB multilingüe o default_code)
rows = env.cr.execute(
    """
    SELECT t.id, t.active, t.default_code, t.name, t.company_id
      FROM product_template t
     WHERE t.active
       AND (t.default_code = 'TIPS'
            OR EXISTS (SELECT 1 FROM jsonb_each_text(t.name) n
                        WHERE lower(n.value) = 'tips'))
    """
) or []
template_id = pick_template(
    [
        {
            "id": row[0],
            "active": row[1],
            "default_code": row[2],
            "names": row[3],
            "company_id": row[4],
        }
        for row in rows
    ]
)
if not template_id:
    # Sin plantilla no hay propina posible: se crea una idempotente con el
    # default_code que busca la_recaida_pos_standard.
    print("No hay plantilla Tips activa; se creará 'Propina' (default_code TIPS).")
    if not (CONFIRMED and not DRY_RUN):
        print("DRY_RUN: no se creó la plantilla.")
        raise SystemExit(0)
    template = env["product.template"].create(
        {
            "name": "Propina",
            "default_code": "TIPS",
            "type": "service",
            "available_in_pos": True,
            "sale_ok": True,
            "purchase_ok": False,
            "taxes_id": [(6, 0, [])],
            "company_id": company.id,
        }
    )
    template_id = template.id
    print(
        f"Plantilla Tips creada: id={template.id} "
        f"variante={template.product_variant_id.id}"
    )
else:
    template = env["product.template"].browse(template_id)
variant = template.product_variant_id
print(
    f"Plantilla Tips activa: id={template.id} "
    f"default_code={template.default_code!r} company={template.company_id.id}; "
    f"variante={variant.id}"
)

# ---- 2/4. variante sin impuestos de venta
tax_ids = template.taxes_id.ids
if tax_ids:
    print(f"Impuestos de venta a limpiar en la variante: {tax_ids}")
    if CONFIRMED and not DRY_RUN:
        template.write({"taxes_id": [(6, 0, [])]})

# ---- 3. POS configs del contexto empresa y sus sesiones abiertas
configs = env["pos.config"].search(
    [("company_id", "in", [company.id, False])]
)
wrong = [(c.id, c.name, c.tip_product_id.id) for c in configs if c.tip_product_id.id != variant.id]
print(
    f"Configs de {company.name!r}: {[c.id for c in configs]}; "
    f"tip_product_id esperado={variant.id}; "
    f"mal configurados={wrong}"
)

open_sessions = env["pos.session"].search(
    [("state", "=", "opened"), ("config_id", "in", configs.ids)]
)
if open_sessions:
    names = ", ".join(open_sessions.mapped("name"))
    if not ALLOW_OPEN_SESSION:
        raise SystemExit(
            f"Cancelado: sesiones POS abiertas ({names}). Cierralas o pasa "
            "ALLOW_OPEN_SESSION=1 si aceptas tocar este contexto con sesiones "
            "abiertas."
        )
    print(f"AVISO: continando con sesiones abiertas: {names}")

if wrong and CONFIRMED and not DRY_RUN:
    env["pos.config"].browse([c[0] for c in wrong]).write(
        {"tip_product_id": variant.id}
    )
    print(f"Corregidos configs: {[c[0] for c in wrong]} -> variante {variant.id}")
elif not wrong:
    print("Nada que corregir: todos los configs ya apuntan a la variante.")

if CONFIRMED and not DRY_RUN:
    env.cr.commit()
    print("Cambios confirmados.")
else:
    print("DRY_RUN: no se escribió nada.")
