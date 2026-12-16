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

try:  # noqa: E402
    import tip_product_utils  # noqa: E402
except ModuleNotFoundError:
    tip_product_utils = None  # type: ignore[assignment]

if tip_product_utils is not None:
    jsonb_names_match = tip_product_utils.jsonb_names_match
    pick_template = tip_product_utils.pick_template
else:
    # `odoo shell` dentro del contenedor no monta scripts/; se replican las
    # reglas puras de scripts/tip_product_utils.py (cubiertas por
    # scripts/test_tip_product_utils.py).
    def jsonb_names_match(names: Any, target: str) -> bool:
        if isinstance(names, dict):
            values = names.values()
        elif isinstance(names, str):
            values = (names,)
        else:
            return False

        def norm(value: Any) -> str:
            return " ".join(str(value).lower().split())

        return norm(target) in {norm(value) for value in values}

    def pick_template(candidates: list[dict[str, Any]]) -> int | None:
        valid = [
            c
            for c in candidates
            if c.get("id") is not None
            and c.get("active")
            and (
                str(c.get("default_code") or "").strip().upper() == "TIPS"
                or jsonb_names_match(c.get("names"), "tips")
            )
        ]
        if not valid:
            return None

        def sort_key(c: dict[str, Any]) -> tuple[int, int, int]:
            return (
                0 if c.get("company_id") else 1,
                0 if str(c.get("default_code") or "").strip().upper() == "TIPS" else 1,
                int(c["id"]),
            )

        return min(valid, key=sort_key)["id"]

company = env["res.company"].search([("name", "=", COMPANY_NAME)], limit=1)
if not company:
    raise SystemExit(f"Empresa {COMPANY_NAME!r} no encontrada")

# ---- 1. plantilla Tips activa (nombre traducido o default_code)
lang_codes = env["res.lang"].search([]).mapped("code") or ["en_US"]
templates = env["product.template"].search(
    ["|", ("default_code", "=", "TIPS"), ("name", "ilike", "tips")],
    order="id",
)
candidates = [
    {
        "id": template.id,
        "active": template.active,
        "default_code": template.default_code,
        "names": {
            code: template.with_context(lang=code).name for code in lang_codes
        },
        "company_id": template.company_id.id or False,
    }
    for template in templates
]
template_id = pick_template(candidates)
duplicate_ids = sorted(
    cast(int, candidate["id"])
    for candidate in candidates
    if template_id and cast(int, candidate["id"]) != template_id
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

if duplicate_ids:
    print(f"Plantillas TIPS duplicadas activas a archivar: {duplicate_ids}")
    if CONFIRMED and not DRY_RUN:
        env["product.template"].browse(duplicate_ids).write({"active": False})
        print(f"Archivadas plantillas duplicadas: {duplicate_ids}")
else:
    print("Sin plantillas TIPS duplicadas activas.")

if CONFIRMED and not DRY_RUN:
    env.cr.commit()
    print("Cambios confirmados.")
else:
    print("DRY_RUN: no se escribió nada.")
